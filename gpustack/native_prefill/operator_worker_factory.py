"""Dormant Worker factory for a committed single-GPU native NIXL role."""

from dataclasses import dataclass
import json
from pathlib import Path
import stat
from threading import RLock

from gpustack.native_prefill.operator_managed_group import (
    GroupIdentity,
    ManagedOperatorGroup,
    OperatorDockerRuntime,
    OperatorRegisteredDispatcher,
)
from gpustack.native_prefill.protected_docker import Component
from gpustack.native_prefill.protected_profile import ProtectedProfile
from gpustack.scheduler.pd_artifact_platform import operator_artifact_requires_worker_claim
from gpustack.schemas.models import ModelInstanceLaunchIdentity, ModelInstanceWorkload


@dataclass(frozen=True)
class LocalModelApproval:
    """An operator-installed Worker profile; never fields on Model/Role input."""

    model_path: Path
    approval_digest: str
    uid: int
    gid: int
    executable: str


@dataclass(frozen=True)
class PreparationTicket:
    instance_id: int
    worker_id: int
    restart: int
    owner: int
    cluster: int
    group: str
    model: int
    spec: str
    revision: int
    role: str
    artifact_approval: str

    @classmethod
    def from_authorized_role(cls, row, role):
        return cls(
            row.id, row.worker_id, row.restart_count or 0, row.owner_principal_id,
            row.cluster_id, row.group_id, row.model_id, row.spec_digest,
            row.pd_revision_id, row.role, role.artifact.operator_approval_digest,
        )


class OperatorWorkerFactory:
    """One group owner installed solely by trusted Worker runtime composition."""

    def __init__(self, authority, engine_client, *, local_profiles):
        self._authority = authority
        self._docker = engine_client
        self._profiles = dict(local_profiles)
        self._groups = {}
        self._preparing = {}
        self._lock = RLock()
        self.dispatcher = OperatorRegisteredDispatcher(authority, approved_runtime=OperatorDockerRuntime())

    def _component(self, row, workload, execution, bound):
        from docker.types import DeviceRequest, Mount

        profile = self._profiles.get((bound.scope, bound.model_id, bound.role))
        model = Path(row.resolved_path) if row.resolved_path else None
        required = execution.plan.roles[bound.role]
        dependencies = dict(bound.facts.dependencies)
        if (
            not isinstance(profile, LocalModelApproval)
            or profile.approval_digest != bound.facts.approval_digest
            or bound.facts.engine_version != "0.33.0" or dependencies.get("nixl") != "1.5.0"
            or profile.executable != "/usr/local/bin/vllm"
            or profile.uid <= 0 or profile.gid <= 0
            or not model or not model.is_absolute() or model != profile.model_path
            or model.resolve(strict=True) != model
            or not model.is_dir() or not (model / "config.json").is_file()
            or (model / "config.json").is_symlink()
            or model.stat().st_mode & (stat.S_IWGRP | stat.S_IWOTH)
            or execution.plan.features
            or required.command_source != "image_entrypoint"
            or required.run_command
            or not isinstance(workload, ModelInstanceWorkload)
            or workload.component is not None
            or len(workload.dp_rank_placements) != 1
        ):
            raise ValueError("operator model/runtime profile is not approved for protected native NIXL")

        rank, = workload.dp_rank_placements
        band = (row.named_ports or {}).get("kv_side_channel")
        if (
            rank.dp_rank != 0 or rank.node_rank != 0
            or rank.gpu_indexes != row.gpu_indexes or rank.api_port != row.port
            or not isinstance(rank.api_port, int) or not 1024 <= rank.api_port <= 65535
            or band is None or band.count != 1 or type(band.base) is not int
            or not 1024 <= band.base <= 65535 or band.base == rank.api_port
        ):
            raise ValueError("operator runtime ports or rank differ from the native registered placement")

        # Intentionally construct only released NIXL (no arbitrary argv, env,
        # remote code or user-selected model mount). The older cache-owner
        # experiments cannot be claimed by importing an unrelated LMCache.
        transfer = {
            "kv_connector": "NixlConnector",
            "kv_role": "kv_producer" if bound.role == "prefill" else "kv_consumer",
            "kv_load_failure_policy": "fail",
            "kv_buffer_device": "cpu",
            "kv_connector_extra_config": {"backends": ["UCX"]},
        }
        mounts = ((str(model), "/approved-model", False),)
        policy = ProtectedProfile(bound.facts.config_digest, profile.uid, profile.gid, mounts, bound.uuid)
        return Component(workload.name, "run", policy, {
            "runtime": "runc", "network_mode": "none", "ipc_mode": "private",
            "cgroupns": "private", "user": f"{profile.uid}:{profile.gid}",
            "read_only": True, "cap_drop": ["ALL"], "security_opt": ["no-new-privileges"],
            "mounts": [Mount("/approved-model", str(model), type="bind", read_only=True,
                             propagation="rprivate")],
            "device_requests": [DeviceRequest(driver="nvidia", device_ids=[bound.uuid],
                                               capabilities=[["gpu"]])],
            "entrypoint": [profile.executable],
            "command": ["serve", "/approved-model", "--host", "0.0.0.0", "--port",
                        str(rank.api_port), "--tensor-parallel-size", "1",
                        "--pipeline-parallel-size", "1", "--max-model-len", "2048",
                        "--enforce-eager", "--kv-transfer-config", json.dumps(transfer, sort_keys=True)],
            "environment": {
                "NVIDIA_DRIVER_CAPABILITIES": "compute,utility",
                "VLLM_NIXL_SIDE_CHANNEL_PORT": str(band.base),
            },
        })

    def accept_preparation(self, manager, row):
        """Capture the managed preparation input before a child may be started."""
        if row.pd_revision_id is None or row.role not in {"prefill", "decode"}:
            return None
        client = manager._clientset.model_instances
        current = client.get(id=row.id, use_cache=False, check_configuration=True)
        execution = client.get_pd_execution_config(id=row.id)
        role = execution.plan.roles.get(row.role)
        if not role or not operator_artifact_requires_worker_claim(role.artifact):
            return None
        manifest = current.distributed_servers
        scope = next((
            scope for scope, model, name in self._profiles
            if scope.principal_id == current.owner_principal_id
            and scope.cluster_id == current.cluster_id
            and model == current.model_id and name == current.role
        ), None)
        profile = self._profiles.get((scope, current.model_id, current.role))
        if (
            current.state != "scheduled" or current.draining_since is not None
            or current.pd_revision_id != row.pd_revision_id
            or current.role != row.role or current.worker_id != manager._worker_id
            or not manifest or manifest.orchestration_mode != "managed"
            or manifest.workloads or manifest.stop_requested or manifest.subordinate_workers
            or len(current.gpu_indexes or ()) != 1 or current.gpu_type != "cuda"
            or execution.plan.features or not profile
            or profile.approval_digest != role.artifact.operator_approval_digest
        ):
            raise ValueError("operator deployment is not eligible for protected managed preparation")
        ticket = PreparationTicket.from_authorized_role(current, role)
        with self._lock:
            prior = self._preparing.get(ticket.instance_id)
            if prior is not None and prior != ticket:
                raise ValueError("operator preparation identity changed before child launch")
            self._preparing[ticket.instance_id] = ticket
        return ticket

    def resolve_private_role(self, manager, current, *, serving, endpoint=None):
        """Return a local pin for a marked role; ordinary deployments return None."""
        if current.pd_revision_id is None or current.role not in {"prefill", "decode"}:
            return None
        clientset = manager._clientset
        config = clientset.model_instances.get_pd_execution_config(id=current.id)
        role = config.plan.roles.get(current.role)
        if not role or not operator_artifact_requires_worker_claim(role.artifact):
            return None
        manifest = current.distributed_servers
        own = [
            item for item in (manifest.workloads or ())
            if item.worker_id == manager._worker_id and len(item.dp_rank_placements) == 1
        ] if manifest else []
        if (
            len(own) != 1 or current.worker_id != manager._worker_id
            or current.state not in ({"running"} if serving else {"starting", "running"})
            or current.draining_since is not None
        ):
            raise ValueError("protected role has no live local managed endpoint")
        item, = own
        rank, = item.dp_rank_placements
        if endpoint is not None and (
            endpoint.model_id != current.model_id or endpoint.instance_id != current.id
            or endpoint.worker_id != current.worker_id
            or endpoint.restart_count is None
            or endpoint.restart_count != (current.restart_count or 0)
            or endpoint.dp_rank != rank.dp_rank or endpoint.port != rank.api_port
            or not rank.ready
        ):
            raise ValueError("protected route is not the authenticated active Worker endpoint")
        host = self.dispatcher.private_host(
            current, name=item.name, port=rank.api_port, dp_rank=rank.dp_rank,
        )
        if serving:
            return host, rank.api_port
        from gpustack.worker.pd_execution import project_pd_execution_model

        model = clientset.models.get(id=current.model_id, use_cache=False)
        return project_pd_execution_model(model, config), host

    def forget_retired_preparation(self, *, instance_id, restart):
        """Only the native Worker runtime retirement completion calls this."""
        with self._lock:
            ticket = self._preparing.get(instance_id)
            if ticket is not None and ticket.restart == restart:
                self._preparing.pop(instance_id)

    def require_prepared_child(self, manager, ticket, row):
        """The native managed process table is authoritative for the actor PID."""
        if not isinstance(ticket, PreparationTicket):
            raise ValueError("operator deployment has no protected preparation ticket")
        child = manager._provisioning_processes.get(row.id)
        if (
            child is None or child.pid is None or child.pid != row.pid
            or ticket.instance_id != row.id or ticket.worker_id != row.worker_id
            or ticket.restart != (row.restart_count or 0) or ticket.role != row.role
            or ticket.owner != row.owner_principal_id or ticket.cluster != row.cluster_id
            or ticket.model != row.model_id or ticket.group != row.group_id
            or ticket.revision != row.pd_revision_id or ticket.spec != row.spec_digest
        ):
            raise ValueError("operator managed actor does not match its preparation ticket")
        return ModelInstanceLaunchIdentity.from_instance(row)

    def prepare_registered(self, manager, row, workload):
        """Input is the formal Worker-managed manifest, not a public request."""
        if row.pd_revision_id is None or row.role not in {"prefill", "decode"}:
            return False
        client = manager._clientset.model_instances
        execution = client.get_pd_execution_config(id=row.id)
        role = execution.plan.roles.get(row.role)
        if not role or not operator_artifact_requires_worker_claim(role.artifact):
            return False
        if getattr(manager, "_operator_managed_factory", None) is not self:
            raise ValueError("operator factory is not enrolled with this Worker")
        with self._lock:
            ticket = self._preparing.get(row.id)
        actor = self.require_prepared_child(manager, ticket, row)
        if ticket.artifact_approval != role.artifact.operator_approval_digest:
            raise ValueError("operator artifact changed between preparation and managed launch")
        launch = self._authority.bind(instance_id=row.id, actor=actor)
        self._authority.require_workload(launch, workload)
        component = self._component(row, workload, execution, launch)
        identity = GroupIdentity.from_launch(launch)
        with self._lock:
            group = self._groups.get(identity)
            if group is None:
                group = ManagedOperatorGroup(
                    identity, self._docker.networks, self._docker.containers, self._docker.images,
                )
                self._groups[identity] = group
            self.dispatcher.register(group, launch=launch, workload_name=workload.name,
                                     components=(component,))
        return True


def read_preparation_projection(clientset, ticket, *, actor_pid=None):
    """Materialize metadata only, under the existing assigned Worker API."""
    from time import monotonic, sleep

    from gpustack.worker.pd_execution import project_pd_execution_model

    if not isinstance(ticket, PreparationTicket):
        raise ValueError("operator preparation requires an authorized ticket")
    end = monotonic() + 8
    while True:
        row = clientset.model_instances.get(
            id=ticket.instance_id, use_cache=False, check_configuration=True,
        )
        config = clientset.model_instances.get_pd_execution_config(id=ticket.instance_id)
        role = config.plan.roles.get(ticket.role)
        if (
            role is None or not operator_artifact_requires_worker_claim(role.artifact)
            or PreparationTicket.from_authorized_role(row, role) != ticket
            or row.draining_since is not None or not row.distributed_servers
            or row.distributed_servers.orchestration_mode != "managed"
            or row.distributed_servers.stop_requested
        ):
            raise ValueError("operator execution changed before managed plan preparation")
        if actor_pid is None and row.state == "scheduled":
            break
        if actor_pid is not None:
            if row.state in {"initializing", "starting"} and row.pid == actor_pid:
                break
            if row.state not in {"scheduled", "initializing"} or (
                row.pid is not None and row.pid != actor_pid
            ):
                raise ValueError("another actor owns the managed preparation generation")
        if monotonic() >= end:
            raise ValueError("managed preparation child did not receive Server assignment")
        sleep(0.1)
    model = clientset.models.get(id=ticket.model, use_cache=False)
    return project_pd_execution_model(model, config)
