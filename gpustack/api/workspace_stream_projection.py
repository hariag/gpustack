"""Opt-in realtime projection from an already-bound workspace worker.

No router registers this seam by default. No upstream bytes, route identifiers,
prompts, or billing data cross the client callback. Unlike buffered capture,
already-emitted text cannot be recalled; each later emission must be authorized.
"""

import asyncio
import hashlib
from dataclasses import dataclass
from enum import Enum
from math import isfinite
from typing import AsyncContextManager, Awaitable, Callable, Iterator, Optional, Union

from gpustack.api.workspace_sse_capture import BoundWorkerSSE, _MAX_SECONDS
from gpustack.api.workspace_sse_terminal import (
    _MAX_BYTES,
    _MAX_EVENT_BYTES,
    _MAX_EVENTS,
    _MAX_SEGMENTS,
    _Progress,
    _events,
    StreamCompletionReceipt,
    StreamProfile,
    StreamSource,
)
from gpustack.api.workspace_terminal_receipt import (
    _InvalidTerminal,
    PilotAttempt,
    WorkerTokenUsage,
)


@dataclass(frozen=True)
class WorkspaceDelta:
    text: str


@dataclass(frozen=True)
class WorkspaceFinished:
    usage: WorkerTokenUsage


WorkspaceStreamEvent = Union[WorkspaceDelta, WorkspaceFinished]


class WorkspaceStreamStatus(str, Enum):
    DISABLED = "disabled"
    NOT_ADMITTED = "not_admitted"
    WITHHELD = "withheld"
    INCOMPLETE = "incomplete"
    FINISHED = "finished"


@dataclass(frozen=True)
class WorkspaceStreamResult:
    status: WorkspaceStreamStatus
    receipt: Optional[StreamCompletionReceipt] = None


class _Frames:
    """Bounded LF/CRLF worker-profile framing across arbitrary byte reads."""

    def __init__(self) -> None:
        self.pending = bytearray()
        self.split_cr = False
        self.events = 0

    def feed(self, chunk: bytes) -> Iterator[bytes]:
        prefix = b"\r" if self.split_cr else b""
        wire = prefix + chunk
        self.split_cr = wire.endswith(b"\r")
        if self.split_cr:
            wire = wire[:-1]
        wire = wire.replace(b"\r\n", b"\n")
        if b"\r" in wire:
            raise _InvalidTerminal("bare carriage return")
        # Including the bounded previous partial frame handles split blank lines.
        frames = (bytes(self.pending) + wire).split(b"\n\n")
        tail = frames.pop()
        if len(tail) > _MAX_EVENT_BYTES + 1:
            raise _InvalidTerminal("unfinished event too large")
        self.pending = bytearray(tail)
        self.events += len(frames)
        if self.events > _MAX_EVENTS:
            raise _InvalidTerminal("too many events")
        for frame in frames:
            if frame:
                # Use the terminal profile's strict UTF-8 and frame parser.
                yield from _events(frame + b"\n\n")

    def complete(self) -> bool:
        return not self.pending and not self.split_cr


async def project_workspace_worker_stream(
    attempt: PilotAttempt,
    *,
    currently_authorized: Callable[[PilotAttempt], Awaitable[bool]],
    open_bound: Callable[[PilotAttempt], AsyncContextManager[BoundWorkerSSE]],
    send_visible: Callable[[WorkspaceStreamEvent], Awaitable[None]],
    observe_verified_engine: Optional[
        Callable[[StreamCompletionReceipt], Awaitable[None]]
    ] = None,
    enabled: bool = False,
    profile: Optional[StreamProfile] = None,
    timeout_seconds: float = _MAX_SECONDS,
) -> WorkspaceStreamResult:
    """Admit once, freshly check the same attempt before every visible event.

    The embedding service must revalidate the immutable actor, tenant, owned or
    shared route, and exact worker using fresh sessions. The trusted sender
    must send (not queue for later) and propagate disconnect/cancellation.
    An awaited send is not browser delivery evidence. No retries or fallback.
    """
    if enabled is not True or profile is not StreamProfile.OPENAI_CHAT_FINAL_USAGE_V1:
        return WorkspaceStreamResult(WorkspaceStreamStatus.DISABLED)
    incomplete = WorkspaceStreamResult(WorkspaceStreamStatus.INCOMPLETE)
    if (
        type(timeout_seconds) not in (int, float)
        or not 0 < timeout_seconds <= _MAX_SECONDS
        or not isfinite(timeout_seconds)
    ):
        return incomplete

    loop = asyncio.get_running_loop()
    stop_at = loop.time() + timeout_seconds
    frames, progress, digest = _Frames(), _Progress(), hashlib.sha256()
    size = segments = 0
    validated_eof = False

    def check_live() -> None:
        # A deadline may elapse during local work without a cancellation
        # callback having run yet. Also don't continue after caught cancel.
        if asyncio.current_task().cancelling():
            raise asyncio.CancelledError
        if loop.time() >= stop_at:
            raise TimeoutError

    async def authorized() -> bool:
        check_live()
        verdict = await currently_authorized(attempt)
        check_live()
        return verdict is True

    try:
        async with asyncio.timeout_at(stop_at):
            if not await authorized():
                return WorkspaceStreamResult(WorkspaceStreamStatus.NOT_ADMITTED)
            async with open_bound(attempt) as response:
                check_live()
                if (
                    response.attempt_id != attempt.attempt_id
                    or response.target != attempt.target
                    or type(response.status) is not int
                    or response.status != 200
                    or not isinstance(response.content_type, str)
                    or response.content_type.partition(";")[0].strip().lower()
                    != "text/event-stream"
                ):
                    return incomplete

                async for chunk in response.chunks:
                    check_live()
                    if type(chunk) is not bytes or not chunk:
                        return incomplete
                    size += len(chunk)
                    segments += 1
                    if size > _MAX_BYTES or segments > _MAX_SEGMENTS:
                        return incomplete
                    digest.update(chunk)
                    for event in frames.feed(chunk):
                        text = progress.accept(event, attempt.expected_engine_model)
                        if text:
                            if not await authorized():
                                return WorkspaceStreamResult(
                                    WorkspaceStreamStatus.WITHHELD
                                )
                            await send_visible(WorkspaceDelta(text))
                            check_live()
                validated_eof = (
                    response.at_clean_eof() is True
                    and frames.complete()
                    and progress.done
                    and progress.upstream_id is not None
                    and progress.finish_reason is not None
                    and progress.usage is not None
                )

            # Even if an adapter swallowed a read error during cleanup,
            # it cannot manufacture the EOF witness or a completion.
            check_live()
            if not validated_eof:
                return incomplete
            receipt = StreamCompletionReceipt(
                attempt.operation_key,
                attempt.attempt_id,
                attempt.target,
                progress.upstream_id,
                attempt.expected_engine_model,
                progress.finish_reason,
                progress.usage,
                digest.hexdigest(),
                profile,
                StreamSource.RAW_BOUND_DIRECT_WORKER,
            )
            # This observer is internal: normal raw EOF and transport closure
            # prove a worker observation, not authorization to disclose it.
            if observe_verified_engine is not None:
                await observe_verified_engine(receipt)
            if not await authorized():
                return WorkspaceStreamResult(WorkspaceStreamStatus.WITHHELD)
            await send_visible(WorkspaceFinished(receipt.usage))
            if asyncio.current_task().cancelling():
                raise asyncio.CancelledError
            # Closure and authorization already preceded the terminal send;
            # don't retract a completion after the send has accepted it.
            return WorkspaceStreamResult(WorkspaceStreamStatus.FINISHED, receipt)
    except Exception:
        # Never expose connector errors or raw bytes. CancelledError escapes.
        return incomplete
