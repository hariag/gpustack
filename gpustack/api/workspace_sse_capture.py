"""Unregistered collector for a prequalified, bounded raw worker SSE stream.

This is not a network connector, a client stream, or a usage writer. Its
callbacks are controlled by the embedding service, never by request fields.
"""

import asyncio
from dataclasses import dataclass
from enum import Enum
from math import isfinite
from typing import AsyncContextManager, AsyncIterable, Awaitable, Callable, Optional
from uuid import UUID

from gpustack.api.workspace_sse_terminal import (
    _MAX_BYTES,
    _MAX_SEGMENTS,
    ObservedWorkerStream,
    StreamCompletionReceipt,
    StreamProfile,
    StreamSource,
    validate_workspace_stream_terminal,
)
from gpustack.api.workspace_terminal_receipt import PilotAttempt, PilotTerminalStatus
from gpustack.api.workspace_worker_binding import VettedPilotTarget

_MAX_SECONDS = 30.0


@dataclass(frozen=True)
class BoundWorkerSSE:
    """Origin identity and HTTP read state from a trusted, direct connector.

    The connector must bind metadata to the actual dispatched connection,
    not echo selectors, infer EOF from [DONE], or normalize any SSE bytes.
    The enclosing async context owns cleanup, including on abort.
    """

    attempt_id: UUID
    target: VettedPilotTarget
    status: int
    content_type: str
    chunks: AsyncIterable[bytes]
    at_clean_eof: Callable[[], bool]


class CaptureStatus(str, Enum):
    DISABLED = "disabled"
    NOT_ADMITTED = "not_admitted"
    WITHHELD = "withheld"
    UNVERIFIED = "unverified"
    OBSERVED = "observed"


@dataclass(frozen=True)
class WorkspaceStreamCapture:
    status: CaptureStatus
    terminal_status: Optional[PilotTerminalStatus] = None
    receipt: Optional[StreamCompletionReceipt] = None


def _unverified(status: PilotTerminalStatus) -> WorkspaceStreamCapture:
    return WorkspaceStreamCapture(CaptureStatus.UNVERIFIED, status)


async def capture_workspace_worker_stream(
    attempt: PilotAttempt,
    *,
    currently_authorized: Callable[[PilotAttempt], Awaitable[bool]],
    open_bound: Callable[[PilotAttempt], AsyncContextManager[BoundWorkerSSE]],
    enabled: bool = False,
    profile: Optional[StreamProfile] = None,
    timeout_seconds: float = _MAX_SECONDS,
) -> WorkspaceStreamCapture:
    """Return terminal evidence only while the exact request remains authorized.

    The authorization callback must freshly vet the frozen actor, consumer,
    route and placement; it must not hold a DB session across worker I/O.
    A successful result is an observation, never a receipt for client delivery.
    No retry is performed. External cancellation propagates to the caller.
    """
    if enabled is not True or profile is not StreamProfile.OPENAI_CHAT_FINAL_USAGE_V1:
        return WorkspaceStreamCapture(CaptureStatus.DISABLED)
    if (
        type(timeout_seconds) not in (int, float)
        or not 0 < timeout_seconds <= _MAX_SECONDS
        or not isfinite(timeout_seconds)
    ):
        return _unverified(PilotTerminalStatus.TRANSPORT_INCOMPLETE)

    # If a bad adapter suppressed an error during context exit, it still
    # cannot supply an observation unless the normal read path created it.
    observation: Optional[ObservedWorkerStream] = None
    try:
        async with asyncio.timeout(timeout_seconds) as deadline:
            if await currently_authorized(attempt) is not True:
                return WorkspaceStreamCapture(CaptureStatus.NOT_ADMITTED)

            async with open_bound(attempt) as response:
                if (
                    response.attempt_id != attempt.attempt_id
                    or response.target != attempt.target
                ):
                    return _unverified(PilotTerminalStatus.UNCORRELATED)
                if type(response.status) is not int or response.status != 200:
                    return _unverified(PilotTerminalStatus.UPSTREAM_FAILURE)
                if (
                    not isinstance(response.content_type, str)
                    or response.content_type.partition(";")[0].strip().lower()
                    != "text/event-stream"
                ):
                    return _unverified(PilotTerminalStatus.INVALID_TERMINAL)

                segments = []
                size = 0
                async for chunk in response.chunks:
                    if type(chunk) is not bytes or not chunk:
                        return _unverified(PilotTerminalStatus.INVALID_TERMINAL)
                    size += len(chunk)
                    if size > _MAX_BYTES or len(segments) >= _MAX_SEGMENTS:
                        return _unverified(PilotTerminalStatus.INVALID_TERMINAL)
                    segments.append(chunk)
                if response.at_clean_eof() is not True:
                    return _unverified(PilotTerminalStatus.TRANSPORT_INCOMPLETE)
                observation = ObservedWorkerStream(
                    response.attempt_id,
                    response.target,
                    StreamSource.RAW_BOUND_DIRECT_WORKER,
                    True,
                    response.status,
                    response.content_type,
                    tuple(segments),
                )

            if observation is None or deadline.expired():
                return _unverified(PilotTerminalStatus.TRANSPORT_INCOMPLETE)
            terminal = validate_workspace_stream_terminal(
                attempt, observation, enabled=True, profile=profile
            )
            if terminal.receipt is None:
                return _unverified(terminal.status)
            if await currently_authorized(attempt) is not True:
                return WorkspaceStreamCapture(CaptureStatus.WITHHELD)
            if deadline.expired():
                return _unverified(PilotTerminalStatus.TRANSPORT_INCOMPLETE)
            return WorkspaceStreamCapture(
                CaptureStatus.OBSERVED, terminal.status, terminal.receipt
            )
    except Exception:
        # No adapter error, route name, target address, prompts or wire bytes
        # leave this closed evidence seam. asyncio.CancelledError propagates.
        return _unverified(PilotTerminalStatus.TRANSPORT_INCOMPLETE)
