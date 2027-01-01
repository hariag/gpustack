"""Private fail-closed launch observation for the organization pilot."""

from dataclasses import dataclass
from datetime import datetime
import re
from typing import Mapping, Optional

from tokenflash.worker.workspace_proxy_fence import WorkspaceProxyTarget


@dataclass(frozen=True)
class DockerLaunchToken:
    container_id: str
    started_at: str
    runtime_restart_count: int


def read_docker_launch_token(
    inspection: Mapping,
    *,
    expected: WorkspaceProxyTarget,
    observed_container_id: str,
) -> Optional[DockerLaunchToken]:
    """Reduce a fresh local runtime inspection to non-secret launch evidence.

    The caller supplies the exact executable ID selected by the local
    TokenFlash workload observer. Never look up a host or container from an
    incoming request.
    """
    state = inspection.get("State")
    config = inspection.get("Config")
    if not isinstance(state, Mapping) or not isinstance(config, Mapping):
        return None
    labels = config.get("Labels")
    restart_count = inspection.get("RestartCount")
    started_at = state.get("StartedAt")
    if (
        not isinstance(labels, Mapping)
        or not re.fullmatch(r"[a-f0-9]{64}", observed_container_id)
        or inspection.get("Id") != observed_container_id
        or labels.get("tokenflash.ai/model-instance-id") != str(expected.instance_id)
        or labels.get("tokenflash.ai/worker-id") != str(expected.worker_id)
        or labels.get("tokenflash.ai/restart-count") != str(expected.restart_count)
        or state.get("Running") is not True
        or state.get("Restarting") is not False
        or state.get("Paused") is not False
        or not isinstance(started_at, str)
        or type(restart_count) is not int
        or restart_count < 0
    ):
        return None
    try:
        ts = datetime.fromisoformat(started_at.removesuffix("Z") + "+00:00")
    except ValueError:
        return None
    if ts.year < 1970:
        return None
    return DockerLaunchToken(observed_container_id, started_at, restart_count)
