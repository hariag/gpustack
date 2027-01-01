"""Default-off policy for a Worker-local protected inference hop."""

from dataclasses import dataclass
from typing import Mapping, Optional
from uuid import UUID

from tokenflash.utils.model_instance_workers import ModelInstanceEndpoint


@dataclass(frozen=True)
class WorkspaceProxyTarget:
    model_id: int
    instance_id: int
    worker_id: int
    restart_count: int


@dataclass(frozen=True)
class WorkspaceProxyFence:
    target: Optional[WorkspaceProxyTarget] = None
    enabled: bool = False

    def fence(
        self,
        endpoint: ModelInstanceEndpoint,
        *,
        expected: WorkspaceProxyTarget,
        attempt_id: UUID,
    ) -> bool:
        """Admit only the same operator-enrolled current launch, never a reused port.

        Invoked only after the direction-specific normal Worker authentication.
        An absent restart count is not the same as restart zero.
        """
        return (
            self.enabled is True
            and self.target is not None
            and expected == self.target
            and attempt_id.int > 0
            and endpoint.restart_count is not None
            and endpoint.dp_rank is None
            and endpoint.component is None
            and endpoint.model_id == expected.model_id
            and endpoint.instance_id == expected.instance_id
            and endpoint.worker_id == expected.worker_id
            and endpoint.restart_count == expected.restart_count
        )


def protected_model_headers(
    request_headers: Mapping[str, str],
    *,
    request_id: UUID,
) -> dict[str, str]:
    """Forward only known model framing, not control-plane or client credentials."""
    allowed = {"accept", "content-type", "content-length"}
    filtered = {
        k.lower(): v for k, v in request_headers.items() if k.lower() in allowed
    }
    filtered["x-request-id"] = str(request_id)
    return filtered
