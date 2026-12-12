"""Realtime projections are not raw SSE, delivery receipts, or billing."""

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timezone
from unittest import IsolatedAsyncioTestCase
from uuid import UUID

from gpustack.api.workspace_inference import CanonicalRoute, WorkspaceInferenceDecision
from gpustack.api.workspace_sse_capture import BoundWorkerSSE
from gpustack.api.workspace_sse_terminal import StreamProfile
from gpustack.api.workspace_stream_projection import (
    WorkspaceDelta,
    WorkspaceFinished,
    WorkspaceStreamStatus,
    project_workspace_worker_stream,
)
from gpustack.api.workspace_target_lookup import CanonicalLocalTarget
from gpustack.api.workspace_terminal_receipt import PilotAttempt
from gpustack.api.workspace_worker_binding import VettedPilotTarget
from gpustack.schemas.model_usage import OperationEnum

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
TARGET = VettedPilotTarget(
    CanonicalLocalTarget(
        WorkspaceInferenceDecision(
            7, 10, CanonicalRoute(101, 20), OperationEnum.CHAT_COMPLETION, None
        ),
        303,
        202,
    ),
    71,
    61,
    62,
    60,
    NOW,
    NOW,
)
ATTEMPT = PilotAttempt(UUID(int=1), UUID(int=2), TARGET, "private-worker-model")
PROFILE = StreamProfile.OPENAI_CHAT_FINAL_USAGE_V1


def event(delta=None, reason=None, usage=None, **override):
    body = json.dumps(
        {
            "id": "private-completion",
            "object": "chat.completion.chunk",
            "model": ATTEMPT.expected_engine_model,
            "choices": (
                []
                if delta is None
                else [{"index": 0, "delta": delta, "finish_reason": reason}]
            ),
            "usage": usage,
            **override,
        },
        ensure_ascii=False,
    )
    return b"data: " + body.encode() + b"\r\n\r\n"


START = event({"role": "assistant"})
FIRST = event({"content": "first \u661f"})
SECOND = event({"content": " second"}, "stop")
USAGE = event(usage={"prompt_tokens": 8, "completion_tokens": 2, "total_tokens": 10})
DONE = b"data: [DONE]\n\n"
TAIL = SECOND + USAGE + DONE
WIRE = START + FIRST + TAIL


class RealtimeProjectionTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.log = []
        self.events = []
        self.chunks = (START + FIRST, TAIL)
        self.verdicts = []
        self.eof = True
        self.mutate_response = {}

    async def authorize(self, attempt):
        self.assertIs(attempt, ATTEMPT)
        self.log.append("auth")
        return self.verdicts.pop(0) if self.verdicts else True

    async def send(self, event):
        self.log.append(type(event).__name__)
        self.events.append(event)

    async def producer(self):
        for index, chunk in enumerate(self.chunks):
            self.log.append(f"read:{index}")
            yield chunk
        self.log.append("eof")

    def response(self, body):
        return replace(
            BoundWorkerSSE(
                ATTEMPT.attempt_id,
                TARGET,
                200,
                "text/event-stream",
                body,
                lambda: self.eof,
            ),
            **self.mutate_response,
        )

    @asynccontextmanager
    async def open(self, attempt):
        self.assertIs(attempt, ATTEMPT)
        self.log.append("open")
        try:
            yield self.response(self.producer())
        finally:
            self.log.append("close")

    async def run_projection(self, **override):
        return await project_workspace_worker_stream(
            ATTEMPT,
            **{
                "currently_authorized": self.authorize,
                "open_bound": self.open,
                "send_visible": self.send,
                "enabled": True,
                "profile": PROFILE,
                **override,
            },
        )

    async def test_delivers_before_reading_next_segment_but_finishes_after_close(self):
        result = await self.run_projection()
        self.assertIs(result.status, WorkspaceStreamStatus.FINISHED)
        self.assertEqual(
            result.receipt.response_sha256, hashlib.sha256(WIRE).hexdigest()
        )
        self.assertEqual(result.receipt.attempt_id, ATTEMPT.attempt_id)
        self.assertEqual(
            self.events[:2], [WorkspaceDelta("first \u661f"), WorkspaceDelta(" second")]
        )
        self.assertIsInstance(self.events[2], WorkspaceFinished)
        self.assertEqual(self.events[2].usage.total_tokens, 10)
        self.assertNotIn("private-completion", str(self.events))
        self.assertNotIn("private-worker-model", str(self.events))
        self.assertEqual(
            self.log,
            [
                "auth",
                "open",
                "read:0",
                "auth",
                "WorkspaceDelta",
                "read:1",
                "auth",
                "WorkspaceDelta",
                "eof",
                "close",
                "auth",
                "WorkspaceFinished",
            ],
        )

    async def test_every_single_byte_split_including_utf8_crlf_and_done(self):
        self.chunks = tuple(bytes([byte]) for byte in WIRE)
        result = await self.run_projection()
        self.assertIs(result.status, WorkspaceStreamStatus.FINISHED)
        self.assertEqual(
            result.receipt.response_sha256, hashlib.sha256(WIRE).hexdigest()
        )
        self.assertEqual(self.events[0], WorkspaceDelta("first \u661f"))

    async def test_off_or_wrong_profile_never_invokes_any_callback(self):
        for setting in (
            {"enabled": False},
            {"enabled": 1},
            {"profile": PROFILE.value},
            {"profile": None},
        ):
            result = await self.run_projection(**setting)
            self.assertIs(result.status, WorkspaceStreamStatus.DISABLED)
        self.assertEqual(self.log, [])

    async def test_initial_denial_never_opens_worker(self):
        self.verdicts = [False]
        result = await self.run_projection()
        self.assertIs(result.status, WorkspaceStreamStatus.NOT_ADMITTED)
        self.assertEqual(self.log, ["auth"])

    async def test_revoke_before_first_delta_emits_nothing_and_closes(self):
        self.verdicts = [True, False]
        result = await self.run_projection()
        self.assertIs(result.status, WorkspaceStreamStatus.WITHHELD)
        self.assertEqual(self.events, [])
        self.assertEqual(self.log, ["auth", "open", "read:0", "auth", "close"])

    async def test_revoke_between_deltas_in_same_read_withholds_remaining_output(self):
        self.chunks = (WIRE,)
        self.verdicts = [True, True, False]
        result = await self.run_projection()
        self.assertIs(result.status, WorkspaceStreamStatus.WITHHELD)
        self.assertIsNone(result.receipt)
        self.assertEqual(self.events, [WorkspaceDelta("first \u661f")])
        self.assertEqual(self.log[-2:], ["auth", "close"])

    async def test_revoke_after_eof_withholds_usage_even_after_two_deltas(self):
        self.verdicts = [True, True, True, False]
        result = await self.run_projection()
        self.assertIs(result.status, WorkspaceStreamStatus.WITHHELD)
        self.assertIsNone(result.receipt)
        self.assertEqual(len(self.events), 2)
        self.assertTrue(all(isinstance(item, WorkspaceDelta) for item in self.events))
        self.assertEqual(self.log[-3:], ["eof", "close", "auth"])

    async def test_clean_eof_false_is_never_completed_even_with_done(self):
        self.eof = False
        result = await self.run_projection()
        self.assertIs(result.status, WorkspaceStreamStatus.INCOMPLETE)
        self.assertIsNone(result.receipt)
        self.assertEqual(len(self.events), 2)

    async def test_wrong_route_attempt_redirect_or_type_never_read(self):
        for update in (
            {"attempt_id": UUID(int=3)},
            {"target": replace(TARGET, model_instance_id=72)},
            {"status": 302},
            {"content_type": "application/json"},
        ):
            self.mutate_response = update
            self.log.clear()
            result = await self.run_projection()
            self.assertIs(result.status, WorkspaceStreamStatus.INCOMPLETE)
            self.assertEqual(self.log, ["auth", "open", "close"])
        self.assertEqual(self.events, [])

    async def test_malformed_or_truncated_attempts_never_finish(self):
        for wire in (
            START + FIRST + event({"content": "bad"}, id="another"),
            START + FIRST + event({"tool_calls": [{"id": "not-projected"}]}),
            WIRE[:-1],
            WIRE + b"truncated",
            WIRE + b":after-terminal\n\n",
            WIRE + b"\n",
            WIRE + b"\r",
            START + b"data: \xff\n\n",
            START + b"x\rwrong\n\n",
        ):
            self.chunks = (wire,)
            self.events.clear()
            result = await self.run_projection()
            self.assertIs(result.status, WorkspaceStreamStatus.INCOMPLETE)
            self.assertIsNone(result.receipt)
            self.assertTrue(
                all(isinstance(item, WorkspaceDelta) for item in self.events)
            )
            self.assertNotIn("not-projected", str(self.events))
            self.assertNotIn("bad", str(self.events))

    async def test_unbounded_input_is_stopped_without_forwarding(self):
        for chunks in (
            (b"x" * (256 * 1024 + 1),),
            (b"x" * (16 * 1024 + 2),),
            (b"\n\n",) * 2049,
            (b"x",) * 4097,
        ):
            self.chunks = chunks
            result = await self.run_projection()
            self.assertIs(result.status, WorkspaceStreamStatus.INCOMPLETE)
        self.assertEqual(self.events, [])

    async def test_sender_disconnect_stops_and_closes_without_reading_next_segment(
        self,
    ):
        async def broken_send(_):
            raise OSError("private-network-error")

        result = await self.run_projection(send_visible=broken_send)
        self.assertIs(result.status, WorkspaceStreamStatus.INCOMPLETE)
        self.assertIsNone(result.receipt)
        self.assertNotIn("read:1", self.log)
        self.assertEqual(self.log[-1], "close")
        self.assertNotIn("private-network-error", str(result))

    async def test_external_cancel_during_backpressured_send_closes(self):
        pending = asyncio.Event()

        async def blocked(_):
            pending.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(self.run_projection(send_visible=blocked))
        await asyncio.wait_for(pending.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.log[-1], "close")
        self.assertNotIn("read:1", self.log)

    async def test_timeout_closes_without_delivery_or_retry(self):
        async def blocked(_):
            await asyncio.Event().wait()

        result = await self.run_projection(send_visible=blocked, timeout_seconds=0.05)
        self.assertIs(result.status, WorkspaceStreamStatus.INCOMPLETE)
        self.assertEqual(self.log, ["auth", "open", "read:0", "auth", "close"])

    async def test_swallowed_worker_read_error_cannot_supply_terminal(self):
        async def broken_wire():
            yield WIRE
            raise OSError("private-network-error")

        @asynccontextmanager
        async def swallowing(_):
            try:
                yield self.response(broken_wire())
            except OSError:
                self.log.append("swallowed")

        result = await self.run_projection(open_bound=swallowing)
        self.assertIs(result.status, WorkspaceStreamStatus.INCOMPLETE)
        self.assertEqual(len(self.events), 2)
        self.assertEqual(self.log[-1], "swallowed")

    async def test_failed_closed_on_authority_unavailable(self):
        async def unavailable(attempt):
            if self.log:
                raise RuntimeError("private database error")
            return await self.authorize(attempt)

        result = await self.run_projection(currently_authorized=unavailable)
        self.assertIs(result.status, WorkspaceStreamStatus.INCOMPLETE)
        self.assertEqual(self.log[-1], "close")
        self.assertEqual(self.events, [])
