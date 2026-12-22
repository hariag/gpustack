"""Closed input adapter for the opt-in NVIDIA WorkerPublic deployment experiment."""

from __future__ import annotations

import re
from dataclasses import dataclass

from gpustack.native_prefill.protected_docker import Component
from gpustack.native_prefill.protected_profile import ProtectedProfile
from gpustack.schemas.models import ModelInstancePublic, ModelInstanceLaunchIdentity
from gpustack.schemas.workers import WorkerPublic


_GPU_UUID = re.compile(
    r"GPU-[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}"
)


@dataclass(frozen=True)
class ApprovedLaunch:
    """Created privately by Worker; not a public model/profile input."""

    placement: ModelInstanceLaunchIdentity
    owner: int
    model: int
    group: str
    spec: str
    role: str
    gpu_uuid: str


def select_assigned_uuid(
    approval: ApprovedLaunch, instance: ModelInstancePublic, worker: WorkerPublic,
) -> str:
    """Internal projection check; does not authorize an active launch by itself."""
    if (
        ModelInstanceLaunchIdentity.from_instance(instance) != approval.placement
        or instance.owner_principal_id != approval.owner
        or instance.model_id != approval.model
        or instance.group_id != approval.group
        or instance.spec_digest != approval.spec
        or instance.role != approval.role
        or approval.role not in {"prefill", "decode"}
        or instance.worker_id != worker.id
        or instance.pd_revision_id is None
        or instance.state != "starting"
        or instance.draining_since is not None
        or instance.distributed_servers
        or instance.gpu_type != "cuda"
        or len(instance.gpu_indexes or ()) != 1
        or not _GPU_UUID.fullmatch(approval.gpu_uuid)
    ):
        raise ValueError("protected model placement is not current")
    devices = worker.status.gpu_devices if worker.status else ()
    matches = [
        d for d in devices or ()
        if d.index == instance.gpu_indexes[0] and d.type == "cuda"
    ]
    if (
        len(matches) != 1
        or (matches[0].vendor or "").lower() != "nvidia"
        or matches[0].uuid != approval.gpu_uuid
        or sum(d.uuid == approval.gpu_uuid for d in devices or ()) != 1
    ):
        raise ValueError("protected GPU identity does not match Worker inventory")
    return approval.gpu_uuid


def resolve_assigned_uuid(clientset, approval: ApprovedLaunch) -> str:
    """Resolve via authenticated no-cache Worker and assigned PD config APIs.

    The config endpoint evaluates the server row's private deletion state and
    Worker assignment. A public instance schema alone cannot prove this.
    Call in the trusted Worker and keep deployment inactive on any error.
    """
    instance = clientset.model_instances.get(
        id=approval.placement.instance_id, use_cache=False, check_configuration=True,
    )
    worker = clientset.workers.get(id=approval.placement.worker_id, use_cache=False)
    selected = select_assigned_uuid(approval, instance, worker)
    config = clientset.model_instances.get_pd_execution_config(instance.id)
    if config is None or approval.role not in config.plan.roles:
        raise ValueError("protected PD execution config is not current")
    return selected


def approved_component(
    label: str, phase: str, policy: ProtectedProfile,
    *, entrypoint: tuple[str, ...], command: tuple[str, ...],
) -> Component:
    """Build actual Docker SDK keys from a vetted local role definition only."""
    from docker.types import DeviceRequest, Mount

    if phase not in {"pause", "init", "run", "restart"} or (
        policy.gpu_uuid is not None and phase != "run"
    ):
        raise ValueError("unsupported protected role")
    if not entrypoint or not entrypoint[0].startswith("/") or (
        policy.gpu_uuid is not None and not _GPU_UUID.fullmatch(policy.gpu_uuid)
    ):
        raise ValueError("invalid protected role executable or GPU identity")
    options = {
        "runtime": "runc",
        "network_mode": "none",
        "ipc_mode": "private",
        "cgroupns": "private",
        "user": f"{policy.role_uid}:{policy.role_gid}",
        "read_only": True,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges"],
        "mounts": [
            Mount(target, source, type="bind", read_only=not writable,
                  propagation="rprivate")
            for source, target, writable in policy.mounts
        ],
        "entrypoint": list(entrypoint),
        "command": list(command),
        "environment": {"NVIDIA_DRIVER_CAPABILITIES": "compute,utility"},
    }
    if policy.gpu_uuid:
        options["device_requests"] = [
            DeviceRequest(driver="nvidia", device_ids=[policy.gpu_uuid],
                          capabilities=[["gpu"]]),
        ]
    else:
        options["environment"]["NVIDIA_VISIBLE_DEVICES"] = "void"
    return Component(label, phase, policy, options)
