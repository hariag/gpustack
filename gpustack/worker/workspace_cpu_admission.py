"""Operator-only review enrollment for the protected standalone CPU pilot."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, ConfigDict

from gpustack.schemas.models import ModelPublic
from gpustack.server.model_revisions import deployment_spec
from gpustack.worker.workspace_cpu_profile import (
    CPUEnrollment,
    CPUProfileRefused,
    CPUSchedule,
    check_cpu_schedule,
)
from gpustack.worker.workspace_cpu_workload import (
    PrivateDockerPolicy,
    ProtectedPayload,
    restrict_cpu_workload,
)

_OPT_IN = "GPUSTACK_PROTECTED_CPU_INFERENCE"


class ProtectedCPUReviewConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: int
    cluster_id: int
    owner_principal_id: int
    worker_id: int
    model_revision: str
    model_image: str
    pause_image: str
    daemon_id: str
    docker_root: str
    readonly_binds: tuple[tuple[str, str], ...]
    uid: int = 1000
    gid: int = 1000


def read_cpu_review_config(config) -> Optional[ProtectedCPUReviewConfig]:
    path = getattr(config, "workspace_cpu_profile_path", None)
    if not path:
        return None
    return ProtectedCPUReviewConfig.model_validate_json(Path(path).read_bytes())


def _stamp(value: dict) -> str:
    blob = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()


def review_capability(config) -> str | None:
    pilot = read_cpu_review_config(config)
    return _stamp(pilot.model_dump(mode="json")) if pilot else None


def model_revision(model) -> str:
    public = ModelPublic.model_validate(model)
    spec = deployment_spec(public)
    spec.update(name=public.name, cluster_id=public.cluster_id)
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


def select_enrollment(config, model):
    pilot = read_cpu_review_config(config)
    marker = (getattr(model, "env", None) or {}).get(_OPT_IN)
    if marker is None and (not pilot or model.id != pilot.model_id):
        return None
    if (
        marker != "1"
        or not pilot
        or model.id != pilot.model_id
        or model.cluster_id != pilot.cluster_id
        or model.owner_principal_id != pilot.owner_principal_id
        or model.backend != "Custom"
        or model.replicas != 1
        or model.roles
        or model.gpu_selector
        or model.gpu_type_selector
        or model.distributed_inference_across_workers
    ):
        raise CPUProfileRefused("protected CPU deployment does not match enrollment")
    if model_revision(model) != pilot.model_revision:
        raise CPUProfileRefused(
            "protected CPU deployment revision does not match enrollment"
        )
    return pilot


def matching_review_worker(config, pilot, worker) -> bool:
    status = worker.status
    return (
        worker.id == pilot.worker_id
        and worker.cluster_id == pilot.cluster_id
        and worker.owner_principal_id == pilot.owner_principal_id
        and status is not None
        and getattr(status, "workspace_cpu_review_capability", None)
        == review_capability(config)
        and not status.gpu_devices
    )


def _placement(pilot, instance, worker, allocation) -> CPUSchedule:
    claim = allocation.computed_resource_claim
    if (
        instance.model_id != pilot.model_id
        or instance.owner_principal_id != pilot.owner_principal_id
        or instance.cluster_id != pilot.cluster_id
        or instance.group_id is not None
        or instance.draining_since is not None
        or claim is None
        or not claim.ram
        or claim.ram <= 0
    ):
        raise CPUProfileRefused("protected CPU allocation lacks placement evidence")
    accelerator = bool(
        allocation.gpu_indexes
        or allocation.gpu_addresses
        or allocation.gpu_type
        or claim.vram
        or claim.offload_layers
        or claim.tensor_split
    )
    distributed = getattr(allocation, "subordinate_workers", None) or getattr(
        getattr(instance, "distributed_servers", None), "subordinate_workers", None
    )
    return CPUSchedule(
        pilot.model_id,
        pilot.cluster_id,
        pilot.owner_principal_id,
        worker.id,
        instance.id,
        instance.restart_count or 0,
        "Custom",
        instance.role,
        (worker.id,) if not distributed else (),
        accelerator,
        False,
    )


def admit_cpu_schedule(config, pilot, instance, candidate) -> bool:
    if not matching_review_worker(config, pilot, candidate.worker):
        raise CPUProfileRefused("protected CPU Worker capability does not match")
    return check_cpu_schedule(
        CPUEnrollment(
            pilot.model_id,
            pilot.cluster_id,
            pilot.owner_principal_id,
            pilot.model_image,
        ),
        _placement(pilot, instance, candidate.worker, candidate),
    )


def _approved_binds(pilot):
    for source, _ in pilot.readonly_binds:
        if Path(source).resolve(strict=True) != Path(source):
            raise CPUProfileRefused("protected asset source must be canonical")
    return frozenset(pilot.readonly_binds)


def deploy_protected_cpu(config, model, instance, worker, clientset, plan) -> bool:
    """Built from normal Worker client/assignment, never inference input."""
    pilot = select_enrollment(config, model)
    if pilot is None:
        return False
    from gpustack_runtime import envs
    from gpustack_runtime.deployer.docker import DockerDeployer

    from gpustack.worker.pd_execution import read_model_for_instance
    from gpustack.worker.workspace_cpu_docker import ProtectedCPUDockerDeployer

    fresh = clientset.model_instances.get(id=instance.id, use_cache=False)
    selected_worker = clientset.workers.get(id=worker.id, use_cache=False)
    fresh_model = read_model_for_instance(clientset, fresh, use_cache=False)
    if (
        select_enrollment(config, fresh_model) != pilot
        or fresh.worker_id != instance.worker_id
        or fresh.worker_id != worker.id
        or fresh.restart_count != instance.restart_count
        or fresh.pid != instance.pid
        or not matching_review_worker(config, pilot, selected_worker)
    ):
        raise CPUProfileRefused("protected CPU Worker assignment changed")
    placement = _placement(pilot, fresh, selected_worker, fresh)
    client = DockerDeployer._get_client(timeout=8)
    if client is None:
        raise CPUProfileRefused("protected CPU Docker endpoint unavailable")
    info = client.info()
    if (
        info.get("ID") != pilot.daemon_id
        or info.get("DockerRootDir") != pilot.docker_root
    ):
        raise CPUProfileRefused("protected CPU boundary does not match enrollment")
    image = client.images.get(plan.containers[0].image).id
    mounts = _approved_binds(pilot)
    protected = restrict_cpu_workload(
        plan,
        enrollment=CPUEnrollment(
            pilot.model_id,
            pilot.cluster_id,
            pilot.owner_principal_id,
            pilot.model_image,
        ),
        placement=placement,
        runtime=PrivateDockerPolicy(
            info["DefaultRuntime"],
            envs.GPUSTACK_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT,
            True,  # This exact private daemon ID/root was enrolled by the operator.
            image,
        ),
        payload=ProtectedPayload(pilot.uid, pilot.gid, mounts),
    )
    ProtectedCPUDockerDeployer(
        daemon_id=pilot.daemon_id,
        docker_root=pilot.docker_root,
        mounts=mounts,
        uid=pilot.uid,
        gid=pilot.gid,
        image=pilot.model_image,
        pause_image=pilot.pause_image,
        labels=protected.labels,
    ).create(workload=protected)
    return True
