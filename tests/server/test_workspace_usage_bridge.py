"""Private real ASGI response and raw SSE, with synthetic authorized workers."""

import asyncio
from contextlib import asynccontextmanager, closing
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

import pytest

from gpustack.api.workspace_inference import CanonicalRoute, WorkspaceInferenceDecision
from gpustack.api.workspace_sse_capture import BoundWorkerSSE
from gpustack.api.workspace_target_lookup import CanonicalLocalTarget
from gpustack.api.workspace_terminal_receipt import PilotAttempt
from gpustack.api.workspace_worker_binding import VettedPilotTarget
from gpustack.schemas.model_usage import OperationEnum
from gpustack.server.workspace_usage_bridge import (
    WorkspaceUsageBridge,
    WorkspaceUsageNotAdmitted,
)
from gpustack.server.workspace_usage_journal import Reservation, WorkspaceUsageJournal

STAGED = datetime(2026, 12, 14, tzinfo=timezone.utc)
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
    STAGED,
    STAGED,
)
MODEL = "synthetic-model"
WIRE_MODEL = "synthetic-direct-engine"
PROMPT = "isolated synthetic text; never retained by journal"


def event(delta=None, reason=None, usage=None):
    return (
        b"data: "
        + json.dumps(
            {
                "id": "isolated-engine-completion",
                "object": "chat.completion.chunk",
                "model": WIRE_MODEL,
                "choices": (
                    []
                    if delta is None
                    else [
                        {
                            "index": 0,
                            "delta": delta,
                            "finish_reason": reason,
                        }
                    ]
                ),
                "usage": usage,
            }
        ).encode()
        + b"\n\n"
    )


FIRST = event({"role": "assistant"}) + event({"content": "first "})
LAST = (
    event({"content": "last"}, "stop")
    + event(
        usage={
            "prompt_tokens": 23,
            "completion_tokens": 5,
            "total_tokens": 28,
        }
    )
    + b"data: [DONE]\n\n"
)


class Memory:
    def __init__(self):
        self.attempts, self.engine, self.outcome = {}, {}, {}

    def reserve(self, attempt):
        key = attempt.intent.key
        already = key in self.attempts
        if not already:
            self.attempts[key] = attempt
        return Reservation(not already, self.attempts[key])

    def record_engine(self, attempt, evidence):
        self.engine[attempt.intent.key] = evidence

    def record_outcome(self, attempt, outcome):
        self.outcome[attempt.intent.key] = outcome


class Traced:
    def __init__(self, store):
        self.store = store
        self.log = []
        self.after_reserve = lambda: None
        self.after_engine = lambda: None

    def reserve(self, attempt):
        result = self.store.reserve(attempt)
        self.log.append(("reserve", result.created))
        self.after_reserve()
        return result

    def record_engine(self, attempt, evidence):
        result = self.store.record_engine(attempt, evidence)
        self.log.append("engine_committed")
        self.after_engine()
        return result

    def record_outcome(self, attempt, outcome):
        self.log.append(outcome.value)
        return self.store.record_outcome(attempt, outcome)


def make_bridge(journal, **overrides):
    return WorkspaceUsageBridge(
        journal,
        **{
            "realm": UUID(int=55),
            "invocation_contract": "synthetic-text-chat-v1",
            "grant_key": b"g" * 32,
            "intent_key": b"i" * 32,
            "evidence_key": b"e" * 32,
            "enabled": True,
            "clock": lambda: 1000,
            **overrides,
        },
    )


class Run:
    def __init__(self, journal=None, **options):
        self.journal = Traced(journal or Memory())
        self.bridge = make_bridge(self.journal, **options)
        self.hits = 0
        self.allowed = True
        self.sent = []
        self.closed = False
        self.clean_eof = True
        self.before_last = lambda: None
        self.frames = FIRST, LAST
        self.final_failure = False
        self.before_final = lambda: None

    def grant(self):
        return self.bridge.issue(
            vetted=TARGET, model_id=MODEL, engine_model=WIRE_MODEL, prompt=PROMPT
        )

    @asynccontextmanager
    async def open(self, attempt, prompt):
        assert prompt == PROMPT
        self.hits += 1

        async def chunks():
            yield self.frames[0]
            self.before_last()
            yield self.frames[1]

        try:
            yield BoundWorkerSSE(
                attempt.attempt_id,
                attempt.target,
                200,
                "text/event-stream",
                chunks(),
                lambda: self.clean_eof,
            )
        finally:
            self.closed = True
            self.journal.log.append("worker_closed")

    async def auth(self, attempt):
        return self.allowed

    async def prepare(self, grant, **overrides):
        attempt = PilotAttempt(grant.key, uuid4(), TARGET, WIRE_MODEL)
        return await self.bridge.prepare_response(
            **{
                "grant": grant,
                "attempt": attempt,
                "prompt": PROMPT,
                "model_id": MODEL,
                "currently_authorized": self.auth,
                "stream_transport": self.open,
                **overrides,
            }
        )

    async def serve(self, response):
        async def receive():
            await asyncio.Future()

        async def send(msg):
            if msg["type"] == "http.response.body" and msg.get("more_body") is False:
                self.before_final()
                if self.final_failure:
                    raise OSError("synthetic ambiguous write")
                self.journal.log.append("asgi_final_accepted")
            self.sent.append(msg)

        await response({"type": "http"}, receive, send)
        return [
            json.loads(msg["body"])
            for msg in self.sent
            if msg.get("body", b"").endswith(b"\n")
        ]


@pytest.mark.asyncio
async def test_eof_and_close_before_engine_then_asgi_and_no_raw_identity():
    run = Run()
    claim = run.grant()
    frames = await run.serve(await run.prepare(claim))
    assert [x[0] for x in frames] == ["delta", "delta", "finish"]
    assert run.journal.log == [
        ("reserve", True),
        "worker_closed",
        "engine_committed",
        "asgi_final_accepted",
        "asgi_sent",
    ]
    assert frames[-1] == ["finish", 10, MODEL, 2, 23, 5]
    evidence = next(iter(run.journal.store.engine.values()))
    assert evidence.total_tokens == 28 and evidence.cached_input_tokens is None
    assert len(evidence.evidence_mac) == 32
    assert "isolated-engine-completion" not in str(run.sent) + repr(evidence)
    assert PROMPT not in repr(run.journal.store.attempts)
    with pytest.raises(WorkspaceUsageNotAdmitted):
        await run.prepare(claim)
    assert run.hits == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["early", "engine", "no_eof", "send_failed"])
async def test_distinguishes_engine_and_client_visibility(when):
    run = Run()
    if when == "early":
        run.before_last = lambda: setattr(run, "allowed", False)
    if when == "engine":
        run.journal.after_engine = lambda: setattr(run, "allowed", False)
    if when == "no_eof":
        run.clean_eof = False
    if when == "send_failed":
        run.final_failure = True
    frames = await run.serve(await run.prepare(run.grant()))
    assert not any(x[0] == "finish" for x in frames)
    assert run.closed and run.hits == 1
    assert bool(run.journal.store.engine) == (when in ("engine", "send_failed"))
    outcomes = [o.value for o in run.journal.store.outcome.values()]
    assert (
        outcomes
        == {
            "early": ["withheld"],
            "engine": ["withheld"],
            "no_eof": ["incomplete"],
            "send_failed": [],
        }[when]
    )


@pytest.mark.asyncio
async def test_refuses_off_wrong_intent_and_renewal_permission_before_reserving():
    run = Run()
    grant = run.grant()
    unauthorized_target = replace(
        TARGET,
        active_target=replace(
            TARGET.active_target,
            decision=replace(TARGET.active_target.decision, actor_id=8),
        ),
    )
    bad = {
        "attempt": PilotAttempt(grant.key, uuid4(), unauthorized_target, WIRE_MODEL),
    }
    for args in [
        dict(prompt=PROMPT + "!"),
        dict(model_id="another"),
        bad,
        dict(attempt=PilotAttempt(uuid4(), uuid4(), TARGET, WIRE_MODEL)),
    ]:
        with pytest.raises(WorkspaceUsageNotAdmitted):
            await run.prepare(grant, **args)
    with pytest.raises(WorkspaceUsageNotAdmitted):
        await run.prepare(replace(grant, expires=999))
    run.allowed = False
    with pytest.raises(WorkspaceUsageNotAdmitted):
        await run.prepare(grant)
    assert not run.journal.log and run.hits == 0
    off = make_bridge(run.journal, enabled=False)
    run.bridge = off
    with pytest.raises(WorkspaceUsageNotAdmitted):
        run.grant()
    with pytest.raises(WorkspaceUsageNotAdmitted):
        await run.prepare(grant)
    assert not run.journal.log


@pytest.mark.asyncio
async def test_timeout_holds_capacity_and_lost_ack_cannot_dispatch():
    run = Run(db_seconds=0.05, slots=1)
    committed = Event()
    release = Event()

    def uncertain():
        committed.set()
        assert release.wait(3)

    run.journal.after_reserve = uncertain
    grant = run.grant()
    try:
        with pytest.raises(TimeoutError):
            await run.prepare(grant)
        assert committed.is_set()
        with pytest.raises(WorkspaceUsageNotAdmitted, match="busy"):
            await run.prepare(run.grant())
    finally:
        release.set()
    async with asyncio.timeout(1):
        while run.bridge._slots.locked():
            await asyncio.sleep(0.01)
    with pytest.raises(WorkspaceUsageNotAdmitted):
        await run.prepare(grant)
    assert len(run.journal.store.attempts) == 1 and run.hits == 0


@pytest.mark.asyncio
async def test_engine_commit_uncertainty_suppresses_finish_without_false_ack():
    run = Run()

    def lost_ack():
        raise OSError("lost synthetic engine commit acknowledgement")

    run.journal.after_engine = lost_ack
    frames = await run.serve(await run.prepare(run.grant()))
    assert [x[0] for x in frames] == ["delta", "delta"]
    assert len(run.journal.store.engine) == 1
    assert list(run.journal.store.outcome.values())[0].value == "incomplete"
    assert "asgi_sent" not in run.journal.log


def _pg_connect():
    import psycopg2

    # Explicitly only in a newly created IPv4 loopback-only namespace.
    assert os.readlink("/proc/self/ns/net") != os.environ["WORKSPACE_BRIDGE_HOST_NETNS"]
    assert {
        row.split(":")[0].strip()
        for row in Path("/proc/net/dev").read_text().splitlines()[2:]
    } == {"lo"}
    return psycopg2.connect(
        host="127.0.0.1",
        port=14571,
        dbname="workspace_bridge_fixture",
        user="workspace_bridge_writer",
        connect_timeout=2,
        options="-c statement_timeout=1000 -c lock_timeout=750",
        application_name="isolated_workspace_bridge_fixture",
    )


def _pg_readback(operation):
    with closing(_pg_connect()) as connection, connection.cursor() as cursor:
        cursor.execute(
            """
             SELECT a.actor, a.consumer, a.route, a.route_owner, e.input_tokens,
                    e.output_tokens, e.total_tokens, e.cached_input_tokens, s.outcome
             FROM workspace_usage_pilot.attempt a
             LEFT JOIN workspace_usage_pilot.engine_terminal e USING (realm,actor,consumer,operation_key)
             LEFT JOIN workspace_usage_pilot.stream_outcome s USING (realm,actor,consumer,operation_key)
             WHERE operation_key=%s
        """,
            (str(operation),),
        )
        return cursor.fetchall()


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("RUN_WORKSPACE_BRIDGE_PG") != "1", reason="isolated PG only"
)
@pytest.mark.parametrize("when", ["normal", "post_eof_revoke", "ambiguous_send"])
async def test_actual_pg_asgi_chain_and_restart_style_reconnection(when):
    run = Run(WorkspaceUsageJournal(_pg_connect))
    claim = run.grant()

    def before_send():
        assert _pg_readback(claim.key) == [(7, 10, 101, 20, 23, 5, 28, None, None)]

    run.before_final = before_send
    if when == "post_eof_revoke":
        run.journal.after_engine = lambda: setattr(run, "allowed", False)
    if when == "ambiguous_send":
        run.final_failure = True
    frames = await run.serve(await run.prepare(claim))
    assert [r[0] for r in frames].count("finish") == int(when == "normal")
    assert _pg_readback(claim.key) == [
        (
            7,
            10,
            101,
            20,
            23,
            5,
            28,
            None,
            {
                "normal": "asgi_sent",
                "post_eof_revoke": "withheld",
                "ambiguous_send": None,
            }[when],
        )
    ]
    fresh = make_bridge(WorkspaceUsageJournal(_pg_connect))
    with pytest.raises(WorkspaceUsageNotAdmitted):
        await fresh.prepare_response(
            grant=claim,
            attempt=PilotAttempt(claim.key, uuid4(), TARGET, WIRE_MODEL),
            model_id=MODEL,
            prompt=PROMPT,
            currently_authorized=run.auth,
            stream_transport=run.open,
        )
    assert run.hits == 1


@pytest.mark.asyncio
async def test_concurrent_disconnect_after_final_send_does_not_cancel_ack_record():
    run = Run()
    grant = run.grant()
    response = await run.prepare(grant)
    peer_finished = asyncio.Event()
    observed = response.on_delivery

    async def slow_observation(status):
        await asyncio.sleep(0.03)
        await observed(status)

    response.on_delivery = slow_observation

    async def receive():
        await peer_finished.wait()
        return {"type": "http.disconnect"}

    async def send(msg):
        if msg["type"] == "http.response.body" and msg.get("more_body") is False:
            assert json.loads(msg["body"])[0] == "finish"
            peer_finished.set()

    await response({"type": "http"}, receive, send)
    assert len(run.journal.store.engine) == 1
    assert [o.value for o in run.journal.store.outcome.values()] == ["asgi_sent"]
