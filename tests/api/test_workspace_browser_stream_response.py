from types import SimpleNamespace
import asyncio
import json
import unittest

from gpustack.api.workspace_browser_stream_response import (
    WorkspaceBrowserStreamResponse as Output,
)
from gpustack.api.workspace_stream_projection import (
    WorkspaceDelta,
    WorkspaceFinished,
    WorkspaceStreamResult,
    WorkspaceStreamStatus,
)
from gpustack.api.workspace_terminal_receipt import WorkerTokenUsage


def receipt(usage):
    # The response only receives an already validated receipt from its trusted
    # producer; projection tests separately verify worker-source correlation.
    return SimpleNamespace(usage=usage)


U = WorkerTokenUsage(26, 11, 37, None)
ST = WorkspaceStreamStatus


def response(produce, org=42, model="b/shared"):
    return Output(organization_id=org, model_id=model, produce=produce)


async def hang():
    await asyncio.Future()


async def run(produce):
    messages = []

    async def send(msg):
        messages.append(msg)

    await response(produce)({"type": "http"}, hang, send)
    return messages


def frames(msgs):
    return [json.loads(x["body"]) for x in msgs[1:] if x.get("body")]


class Cases(unittest.IsolatedAsyncioTestCase):
    async def test_success_two_typed_frames(self):
        async def p(emit):
            await emit(WorkspaceDelta("你好 "))
            await emit(WorkspaceDelta("Qwen"))
            await emit(WorkspaceFinished(U))
            return WorkspaceStreamResult(ST.FINISHED, receipt(U))

        r = await run(p)
        self.assertEqual(r[0]["status"], 200)
        self.assertIn(
            (b"content-type", b"application/x-ndjson; charset=utf-8"), r[0]["headers"]
        )
        self.assertNotIn(b"content-length", dict(r[0]["headers"]))
        self.assertEqual(
            frames(r),
            [
                ["delta", 42, "b/shared", 0, "你好 "],
                ["delta", 42, "b/shared", 1, "Qwen"],
                ["finish", 42, "b/shared", 2, 26, 11],
            ],
        )
        self.assertFalse(r[-1]["more_body"])

    async def test_pre_admission_denied_disabled_and_incomplete(self):
        for st, expected in [
            (ST.DISABLED, 404),
            (ST.NOT_ADMITTED, 403),
            (ST.INCOMPLETE, 503),
        ]:

            async def p(emit):
                return WorkspaceStreamResult(st)

            r = await run(p)
            self.assertEqual(r[0]["status"], expected)
            self.assertEqual(frames(r), [{"error": "Workspace stream unavailable"}])

    async def test_revoke_after_first_text_no_terminal_or_hidden_error(self):
        async def p(emit):
            await emit(WorkspaceDelta("first"))
            return WorkspaceStreamResult(ST.WITHHELD)

        r = await run(p)
        self.assertEqual(frames(r), [["delta", 42, "b/shared", 0, "first"]])
        self.assertEqual(
            r[-1], {"type": "http.response.body", "body": b"", "more_body": False}
        )

    async def test_early_terminal_is_not_published_before_finishing(self):
        async def p(emit):
            await emit(WorkspaceDelta("first"))
            await emit(WorkspaceFinished(U))
            return WorkspaceStreamResult(ST.WITHHELD)

        self.assertEqual(frames(await run(p)), [["delta", 42, "b/shared", 0, "first"]])

    async def test_missing_receipt_or_mismatched_usage_never_published(self):
        for rec in (None, receipt(WorkerTokenUsage(13, 2, 15, None))):

            async def p(emit):
                await emit(WorkspaceDelta("first"))
                await emit(WorkspaceFinished(U))
                return WorkspaceStreamResult(ST.FINISHED, rec)

            self.assertEqual(
                frames(await run(p)), [["delta", 42, "b/shared", 0, "first"]]
            )

    async def test_double_terminal_and_delta_after_terminal_fail(self):
        for event in (WorkspaceFinished(U), WorkspaceDelta("invalid later")):

            async def p(emit):
                await emit(WorkspaceDelta("first"))
                await emit(WorkspaceFinished(U))
                with self.assertRaises(ValueError):
                    await emit(event)
                return WorkspaceStreamResult(ST.FINISHED, receipt(U))

            self.assertEqual(
                frames(await run(p)), [["delta", 42, "b/shared", 0, "first"]]
            )

    async def test_oversized_and_whitespace_only(self):
        async def p(emit):
            await emit(WorkspaceDelta("x" * 20000))

        self.assertEqual((await run(p))[0]["status"], 503)

        async def whitespace(emit):
            await emit(WorkspaceDelta(" "))
            await emit(WorkspaceFinished(U))
            return WorkspaceStreamResult(ST.FINISHED, receipt(U))

        self.assertEqual(
            frames(await run(whitespace)), [["delta", 42, "b/shared", 0, " "]]
        )

    async def test_real_backpressure_no_producer_queue_and_disconnect(self):
        accepted = asyncio.Event()
        gone = asyncio.Event()
        closed = asyncio.Event()
        after = []

        async def p(emit):
            try:
                await emit(WorkspaceDelta("pending"))
                after.append("resume")
                await emit(WorkspaceDelta("never queued"))
            finally:
                closed.set()

        async def receive():
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send(msg):
            if msg["type"] == "http.response.body":
                accepted.set()
                await hang()

        task = asyncio.create_task(response(p)({"type": "http"}, receive, send))
        await asyncio.wait_for(accepted.wait(), 1)
        self.assertEqual(after, [])
        gone.set()
        await asyncio.wait_for(task, 1)
        self.assertTrue(closed.is_set())
        self.assertEqual(after, [])

    async def test_closed_send_is_not_retried(self):
        messages = []

        async def p(emit):
            await emit(WorkspaceDelta("first"))
            raise AssertionError("should not resume after disconnect")

        async def send(msg):
            messages.append(msg["type"])
            if msg["type"] == "http.response.body":
                raise ConnectionResetError

        await response(p)({"type": "http"}, hang, send)
        self.assertEqual(messages, ["http.response.start", "http.response.body"])

    async def test_parent_cancel_releases_held_producer(self):
        ready = asyncio.Event()
        closed = asyncio.Event()

        async def p(emit):
            try:
                ready.set()
                await hang()
            finally:
                closed.set()

        async def send(msg):
            raise AssertionError("nothing was sent")

        task = asyncio.create_task(response(p)({"type": "http"}, hang, send))
        await asyncio.wait_for(ready.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(closed.is_set())

    async def test_unsafe_local_configuration_rejected(self):
        for org, model in [(True, "m"), (0, "m"), (42, "bad\n"), (42, " m"), (42, "")]:
            with self.assertRaises(ValueError):
                response(hang, org, model)
