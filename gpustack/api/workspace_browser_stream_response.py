"""Bounded ASGI projection for a separately enabled organization stream lab.

This response neither authenticates nor registers a route. It consumes only a
trusted projector with fresh authorization and an immutable workspace attempt.
"""

import asyncio
import json
from typing import Awaitable, Callable, Optional

from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from gpustack.api.workspace_stream_projection import (
    WorkspaceDelta,
    WorkspaceFinished,
    WorkspaceStreamEvent,
    WorkspaceStreamResult,
    WorkspaceStreamStatus,
)

_MAX_WIRE_BYTES = 128 * 1024
_MAX_RECORD_BYTES = 16 * 1024
_MAX_RECORDS = 256

_NO_STORE = [
    (b"cache-control", b"no-store"),
    (b"x-content-type-options", b"nosniff"),
]
_STREAM_HEADERS = [
    *_NO_STORE,
    (b"content-type", b"application/x-ndjson; charset=utf-8"),
    (b"x-accel-buffering", b"no"),
]

Sender = Callable[[WorkspaceStreamEvent], Awaitable[None]]
Producer = Callable[[Sender], Awaitable[WorkspaceStreamResult]]


def _bounded_count(value: object) -> bool:
    return type(value) is int and 0 < value <= 1_000_000


def _delivery_status(disclosed: bool, result) -> WorkspaceStreamStatus:
    if disclosed:
        return WorkspaceStreamStatus.FINISHED
    if result is not None and result.status in (
        WorkspaceStreamStatus.WITHHELD,
        WorkspaceStreamStatus.NOT_ADMITTED,
    ):
        return WorkspaceStreamStatus.WITHHELD
    return WorkspaceStreamStatus.INCOMPLETE


class WorkspaceBrowserStreamResponse(Response):
    """Write each authorized delta directly; publish completion only once.

    A client disconnect cancels and joins the producer. No async queue holds
    authorized content past the next authorization check. Pass only a producer
    bound to the caller's original identity, scope, canonical route and worker.
    """

    def __init__(
        self,
        *,
        organization_id: int,
        model_id: str,
        produce: Producer,
        on_delivery: Optional[
            Callable[[WorkspaceStreamStatus], Awaitable[None]]
        ] = None,
    ) -> None:
        if (
            type(organization_id) is not int
            or not 0 < organization_id <= 2147483647
            or not isinstance(model_id, str)
            or not 0 < len(model_id) <= 255
            or model_id.strip() != model_id
            or any(ord(char) < 32 or ord(char) == 127 for char in model_id)
        ):
            raise ValueError("invalid organization stream identity")
        super().__init__(status_code=200)
        self.organization_id = organization_id
        self.model_id = model_id
        self.produce = produce
        self.on_delivery = on_delivery

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def listen() -> None:
            # Body parsing completed before constructing this response.
            while (await receive())["type"] != "http.disconnect":
                pass

        delivery: Optional[WorkspaceStreamStatus] = None

        def accepted(status: WorkspaceStreamStatus) -> None:
            nonlocal delivery
            delivery = status

        watcher = asyncio.create_task(listen())
        writer = asyncio.create_task(self._write(send, watcher, accepted))
        try:
            done, _ = await asyncio.wait(
                (watcher, writer), return_when=asyncio.FIRST_COMPLETED
            )
            if watcher in done:
                # A receive failure is also a loss of the verified transport.
                # Do not continue emission when the listener cannot certify it.
                try:
                    watcher.result()
                except OSError:
                    pass
                return
            writer.result()
        finally:
            for task in (watcher, writer):
                if not task.done():
                    task.cancel()
            await asyncio.gather(watcher, writer, return_exceptions=True)
            if delivery is not None and self.on_delivery is not None:
                # Once send returned, an immediately reported disconnect can
                # end the writer but must not cancel the separate observation.
                try:
                    await self.on_delivery(delivery)
                except Exception:
                    # No row means unknown. Never retract an accepted body or
                    # authorize a replacement dispatch on a journal failure.
                    pass

    async def _write(
        self,
        send: Send,
        watcher: asyncio.Task,
        accepted: Callable[[WorkspaceStreamStatus], None],
    ) -> None:
        started = False
        broken = False
        invalid = False
        terminal: Optional[WorkspaceFinished] = None
        total = sequence = 0
        saw_non_space = False

        async def direct(message) -> None:
            nonlocal broken
            if watcher.done():
                raise asyncio.CancelledError
            try:
                await send(message)
            except OSError:
                broken = True
                raise

        def encode(kind: str, *payload: object) -> bytes:
            if sequence >= _MAX_RECORDS:
                raise ValueError("workspace stream event limit")
            raw = json.dumps(
                [kind, self.organization_id, self.model_id, sequence, *payload],
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
            if len(raw) > _MAX_RECORD_BYTES or total + len(raw) + 1 > _MAX_WIRE_BYTES:
                raise ValueError("workspace stream byte limit")
            return raw + b"\n"

        async def offer(event: WorkspaceStreamEvent) -> None:
            nonlocal started, invalid, terminal, total, sequence, saw_non_space
            try:
                if terminal is not None or invalid or broken:
                    raise ValueError("unexpected workspace stream event")
                if isinstance(event, WorkspaceFinished):
                    # Never publish a terminal line before the projector itself
                    # returns FINISHED with its real verified completion receipt.
                    terminal = event
                    return
                if not isinstance(event, WorkspaceDelta) or not event.text:
                    raise ValueError("invalid workspace delta")
                if not isinstance(event.text, str):
                    raise ValueError("workspace delta text must be a string")
                body = encode("delta", event.text)
                if not started:
                    await direct(
                        {
                            "type": "http.response.start",
                            "status": 200,
                            "headers": _STREAM_HEADERS,
                        }
                    )
                    started = True
                await direct(
                    {"type": "http.response.body", "body": body, "more_body": True}
                )
                saw_non_space = saw_non_space or bool(event.text.strip())
                total += len(body)
                sequence += 1
            except Exception:
                invalid = True
                raise

        result = None
        try:
            result = await self.produce(offer)
        except Exception:
            invalid = True
        if broken or watcher.done():
            return

        if not started:
            status = 503
            if not invalid and result is not None:
                if result.status is WorkspaceStreamStatus.NOT_ADMITTED:
                    status = 403
                elif result.status is WorkspaceStreamStatus.DISABLED:
                    status = 404
            body = b'{"error":"Workspace stream unavailable"}'
            await direct(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [
                        *_NO_STORE,
                        (b"content-type", b"application/json"),
                    ],
                }
            )
            await direct({"type": "http.response.body", "body": body})
            accepted(_delivery_status(False, result))
            return

        final = b""
        if (
            not invalid
            and saw_non_space
            and terminal is not None
            and result is not None
            and result.status is WorkspaceStreamStatus.FINISHED
            and result.receipt is not None
            and result.receipt.usage == terminal.usage
            and _bounded_count(terminal.usage.input_tokens)
            and _bounded_count(terminal.usage.output_tokens)
        ):
            try:
                final = encode(
                    "finish", terminal.usage.input_tokens, terminal.usage.output_tokens
                )
            except (ValueError, UnicodeError):
                pass
        # OSError is normal if a peer goes away immediately after the final
        # authorization or after the partial response; don't retry or fall back.
        try:
            await direct(
                {"type": "http.response.body", "body": final, "more_body": False}
            )
        except OSError:
            return
        accepted(_delivery_status(bool(final), result))
