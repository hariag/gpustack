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


class OperatorWorkerFactory:
    """One group owner installed solely by trusted Worker runtime composition."""

    def __init__(self, authority, engine_client, *, local_profiles):
        self._authority = authority
        self._docker = engine_client
        self._profiles = dict(local_profiles)
        self._groups = {}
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

    def prepare_registered(self, manager, row, workload):
        """Input is the formal Worker-managed manifest, not a public request."""
        if row.pd_revision_id is None or row.role not in {"prefill", "decode"}:
            return False
        client = manager._clientset.model_instances
        execution = client.get_pd_execution_config(id=row.id)
        role = execution.plan.roles.get(row.role)
        if not role or not operator_artifact_requires_worker_claim(role.artifact):
            return False
        actor = ModelInstanceLaunchIdentity.from_instance(row)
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
