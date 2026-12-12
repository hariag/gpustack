"""Bounded, default-closed collector tests, with no real request or ledger."""

import asyncio
import hashlib
import json
from contextlib import aclosing, asynccontextmanager
from dataclasses import replace
from datetime import datetime, timezone
from unittest import IsolatedAsyncioTestCase
from uuid import UUID

from gpustack.api.workspace_inference import CanonicalRoute, WorkspaceInferenceDecision
from gpustack.api.workspace_sse_capture import (
    BoundWorkerSSE,
    CaptureStatus,
    capture_workspace_worker_stream,
)
from gpustack.api.workspace_sse_terminal import StreamProfile
from gpustack.api.workspace_target_lookup import CanonicalLocalTarget
from gpustack.api.workspace_terminal_receipt import PilotAttempt, PilotTerminalStatus
from gpustack.api.workspace_worker_binding import VettedPilotTarget
from gpustack.schemas.model_usage import OperationEnum

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
DECISION = WorkspaceInferenceDecision(
    7, 10, CanonicalRoute(101, 20), OperationEnum.CHAT_COMPLETION, None
)
TARGET = VettedPilotTarget(
    CanonicalLocalTarget(DECISION, 303, 202), 71, 61, 62, 60, NOW, NOW
)
ATTEMPT = PilotAttempt(UUID(int=1), UUID(int=2), TARGET, "capture-pilot")
PROFILE = StreamProfile.OPENAI_CHAT_FINAL_USAGE_V1
COMMON = {
    "id": "capture-test",
    "object": "chat.completion.chunk",
    "model": ATTEMPT.expected_engine_model,
}
COUNTS = {"prompt_tokens": 8, "completion_tokens": 2, "total_tokens": 10}
DONE = b"data: [DONE]\r\n\r\n"


def event(choices, usage):
    body = json.dumps({**COMMON, "choices": choices, "usage": usage})
    return b"data: " + body.encode() + b"\r\n\r\n"


WIRE = (
    event(
        [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
        None,
    )
    + event(
        [{"index": 0, "delta": {"content": "blue"}, "finish_reason": "stop"}],
        None,
    )
    + event([], COUNTS)
    + DONE
)


class CollectorTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.roles = [True, True]
        self.segments = (WIRE[:1], WIRE[1:47], WIRE[47:])
        self.reads = 0
        self.clean_eof = True

    async def authorization(self, attempt):
        self.assertIs(attempt, ATTEMPT)
        self.calls.append("authority")
        return self.roles.pop(0)

    async def frames(self):
        for chunk in self.segments:
            self.reads += 1
            yield chunk
        self.calls.append("iter_done")

    def response(self):
        return BoundWorkerSSE(
            ATTEMPT.attempt_id,
            TARGET,
            200,
            "text/event-stream; charset=utf-8",
            self.frames(),
            self.eof,
        )

    def eof(self):
        self.calls.append("clean_eof")
        return self.clean_eof

    @asynccontextmanager
    async def bound(self, attempt):
        self.assertIs(attempt, ATTEMPT)
        self.calls.append("entered")
        try:
            yield self.response()
        finally:
            self.calls.append("closed")

    async def run_capture(self, **changes):
        opts = {
            "currently_authorized": self.authorization,
            "open_bound": self.bound,
            "enabled": True,
            "profile": PROFILE,
            **changes,
        }
        return await capture_workspace_worker_stream(ATTEMPT, **opts)

    async def test_positive_matches_exact_worker_bytes_and_closes_before_recheck(self):
        result = await self.run_capture()
        self.assertEqual(result.status, CaptureStatus.OBSERVED)
        self.assertEqual(result.terminal_status, PilotTerminalStatus.WORKER_COMPLETED)
        self.assertIs(result.receipt.target, TARGET)
        self.assertEqual(result.receipt.operation_key, ATTEMPT.operation_key)
        self.assertEqual(result.receipt.attempt_id, ATTEMPT.attempt_id)
        self.assertEqual(
            result.receipt.response_sha256, hashlib.sha256(WIRE).hexdigest()
        )
        self.assertEqual(result.receipt.usage.total_tokens, 10)
        self.assertFalse(hasattr(result, "body"))
        self.assertFalse(hasattr(result, "client_delivered"))
        self.assertEqual(
            self.calls,
            ["authority", "entered", "iter_done", "clean_eof", "closed", "authority"],
        )

    async def test_default_off_and_wrong_profile_never_call_authorization_or_worker(
        self,
    ):
        for opts in ({"enabled": False}, {"enabled": 1}, {"profile": PROFILE.value}):
            with self.subTest(opts=opts):
                result = await self.run_capture(**opts)
                self.assertIs(result.status, CaptureStatus.DISABLED)
                self.assertIsNone(result.receipt)
        self.assertEqual(self.calls, [])

    async def test_initial_denial_cannot_open_or_read_a_worker(self):
        self.roles = [False]
        result = await self.run_capture()
        self.assertIs(result.status, CaptureStatus.NOT_ADMITTED)
        self.assertEqual(self.calls, ["authority"])
        self.assertEqual(self.reads, 0)

    async def test_exit_revocation_withholds_even_a_complete_worker_observation(self):
        self.roles = [True, False]
        result = await self.run_capture()
        self.assertIs(result.status, CaptureStatus.WITHHELD)
        self.assertIsNone(result.receipt)
        self.assertEqual(self.calls[-2:], ["closed", "authority"])

    async def test_affinity_and_http_metadata_are_checked_before_reading(self):
        controls = (
            ({"attempt_id": UUID(int=9)}, PilotTerminalStatus.UNCORRELATED),
            (
                {"target": replace(TARGET, model_instance_id=77)},
                PilotTerminalStatus.UNCORRELATED,
            ),
            ({"status": 302}, PilotTerminalStatus.UPSTREAM_FAILURE),
            (
                {"content_type": "application/json"},
                PilotTerminalStatus.INVALID_TERMINAL,
            ),
        )
        for change, expected in controls:

            @asynccontextmanager
            async def mismatch(attempt):
                response = self.response()
                # Do not leave the test iterator open on the no-read path.
                async with aclosing(response.chunks):
                    yield replace(response, **change)

            with self.subTest(change=change):
                self.roles = [True, True]
                self.calls = []
                result = await self.run_capture(open_bound=mismatch)
                self.assertIs(result.status, CaptureStatus.UNVERIFIED)
                self.assertIs(result.terminal_status, expected)
                self.assertIsNone(result.receipt)
                self.assertEqual(self.calls, ["authority"])
        self.assertEqual(self.reads, 0)

    async def test_missing_real_eof_cannot_be_inferred_from_done(self):
        self.clean_eof = False
        result = await self.run_capture()
        self.assertIs(result.terminal_status, PilotTerminalStatus.TRANSPORT_INCOMPLETE)
        self.assertIsNone(result.receipt)
        self.assertEqual(self.calls[-2:], ["clean_eof", "closed"])

    async def test_truncated_or_untyped_bytes_never_return_a_receipt(self):
        for segments in ((WIRE[: -len(DONE)],), (b"", WIRE), ("not wire bytes",)):
            with self.subTest(segments=len(segments)):
                self.roles = [True, True]
                self.segments = segments
                result = await self.run_capture()
                self.assertIs(result.status, CaptureStatus.UNVERIFIED)
                self.assertIsNone(result.receipt)

    async def test_collection_stops_before_reading_past_byte_or_segment_limit(self):
        for chunks, observed in (
            ((b"x" * (256 * 1024 + 1), b"never"), 1),
            ((b"x",) * 4100, 4097),
        ):
            with self.subTest(chunks=len(chunks)):
                self.roles = [True, True]
                self.segments = chunks
                self.reads = 0
                result = await self.run_capture()
                self.assertIs(
                    result.terminal_status, PilotTerminalStatus.INVALID_TERMINAL
                )
                self.assertIsNone(result.receipt)
                self.assertEqual(self.reads, observed)

    async def test_producer_or_cleanup_failure_does_not_complete(self):
        async def cut_wire():
            yield WIRE
            raise OSError("body transport closed")

        @asynccontextmanager
        async def broken_read(attempt):
            yield replace(self.response(), chunks=cut_wire())

        @asynccontextmanager
        async def swallowed_error(attempt):
            try:
                yield replace(self.response(), chunks=cut_wire())
            except OSError:
                pass

        @asynccontextmanager
        async def broken_close(attempt):
            try:
                yield self.response()
            finally:
                raise OSError("connector cleanup failed")

        for opener in (broken_read, swallowed_error, broken_close):
            with self.subTest(opener=opener.__name__):
                self.roles = [True, True]
                result = await self.run_capture(open_bound=opener)
                self.assertIs(result.status, CaptureStatus.UNVERIFIED)
                self.assertIsNone(result.receipt)

    async def test_external_cancel_propagates_and_closes_connector(self):
        reading = asyncio.Event()
        closed = asyncio.Event()

        async def wait_for_body():
            reading.set()
            await asyncio.Event().wait()
            yield WIRE

        @asynccontextmanager
        async def pending(attempt):
            try:
                yield replace(self.response(), chunks=wait_for_body())
            finally:
                closed.set()

        task = asyncio.create_task(self.run_capture(open_bound=pending))
        await asyncio.wait_for(reading.wait(), timeout=1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(closed.is_set())
        self.assertEqual(self.calls, ["authority"])

    async def test_total_read_timeout_closes_no_dispatch_retry(self):
        opens = []
        closed = asyncio.Event()

        async def never_ends():
            yield WIRE
            await asyncio.Event().wait()

        @asynccontextmanager
        async def pending(attempt):
            opens.append(attempt)
            try:
                yield replace(self.response(), chunks=never_ends())
            finally:
                closed.set()

        result = await self.run_capture(open_bound=pending, timeout_seconds=0.04)
        self.assertIs(result.terminal_status, PilotTerminalStatus.TRANSPORT_INCOMPLETE)
        self.assertIsNone(result.receipt)
        self.assertEqual(opens, [ATTEMPT])
        self.assertTrue(closed.is_set())
        self.assertEqual(self.calls, ["authority"])

    async def test_total_timeout_also_covers_exit_authority(self):
        auth_seen = []

        async def authority(attempt):
            auth_seen.append(attempt)
            if len(auth_seen) == 1:
                return True
            await asyncio.Event().wait()
            self.fail("exit authority must time out")

        result = await self.run_capture(
            currently_authorized=authority, timeout_seconds=0.04
        )
        self.assertIs(result.terminal_status, PilotTerminalStatus.TRANSPORT_INCOMPLETE)
        self.assertIsNone(result.receipt)
        self.assertEqual(auth_seen, [ATTEMPT, ATTEMPT])
        self.assertEqual(self.calls[-1], "closed")
