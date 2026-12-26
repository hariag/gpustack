"""Proof from the normal Worker manager and exact protected Docker executable."""

from dataclasses import dataclass
from typing import Optional

from gpustack_runtime.deployer import get_workload

from gpustack.schemas.models import ModelInstanceLaunchIdentity
from gpustack.worker.workspace_docker_incarnation import (
    DockerLaunchToken,
    read_docker_launch_token,
)
from gpustack.worker.workspace_proxy_fence import WorkspaceProxyTarget


@dataclass(frozen=True)
class ProtectedCPULaunch:
    manager: ModelInstanceLaunchIdentity
    runtime: DockerLaunchToken

    def __hash__(self):
        return hash(
            (
                self.manager.instance_id,
                self.manager.worker_id,
                self.manager.pid,
                self.manager.restart_count,
                self.runtime,
            )
        )


def _local_identity(manager, target):
    local = manager._model_instance_by_instance_id.get(target.instance_id)
    if local is None or local.model_id != target.model_id:
        return None
    identity = ModelInstanceLaunchIdentity.from_instance(local)
    if (
        identity is None
        or identity.worker_id != target.worker_id
        or identity.restart_count != target.restart_count
        or identity.pid <= 0
    ):
        return None
    return local, identity


def observe_protected_cpu(
    manager,
    docker_client,
    target: WorkspaceProxyTarget,
    *,
    image: str,
    port: int,
) -> Optional[ProtectedCPULaunch]:
    """Get a new runtime observation; reject stale local/watched generations."""
    first = _local_identity(manager, target)
    if first is None:
        return None
    instance, local = first
    endpoint = manager.get_instance_endpoint_by_model_instance_id(
        target.instance_id,
        model_id=target.model_id,
    )
    if (
        endpoint is None
        or endpoint.worker_id != target.worker_id
        or endpoint.restart_count != target.restart_count
        or endpoint.port != port
    ):
        return None
    snapshot = get_workload(instance.name)
    if snapshot is None or len(snapshot.executable or []) != 1:
        return None
    executable = snapshot.executable[0].token
    inspection = docker_client.api.inspect_container(executable)
    host = inspection.get("HostConfig") or {}
    config = inspection.get("Config") or {}
    labels = config.get("Labels") or {}
    if (
        labels.get("gpustack.ai/cpu-inference-profile") != "v1"
        or inspection.get("Image") != image
        or host.get("Runtime") != "runc"
        or host.get("Privileged") is not False
        or host.get("ReadonlyRootfs") is not True
        or host.get("CapDrop") != ["ALL"]
        or any(
            host.get(key) for key in ("Devices", "DeviceRequests", "DeviceCgroupRules")
        )
    ):
        return None
    launch = read_docker_launch_token(
        inspection,
        expected=target,
        observed_container_id=executable,
    )
    fresh = _local_identity(manager, target)
    if launch is None or fresh is None or fresh[1] != local:
        return None
    return ProtectedCPULaunch(local, launch)
