"""Admission adapter tests, using real transactions and synthetic pilot identity."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import date, datetime, timezone
from hashlib import sha256
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import insert, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tokenflash.api.workspace_inference import (
    CanonicalRoute,
    WorkspaceInferenceDecision,
)
from tokenflash.api.workspace_target_lookup import CanonicalLocalTarget
from tokenflash.api.workspace_terminal_receipt import PilotAttempt
from tokenflash.api.workspace_worker_binding import VettedPilotTarget
from tokenflash.schemas.model_usage import OperationEnum
from tokenflash.server.organization_quota import org_quota_counter, quota_metadata
from tokenflash.server.workspace_quota_admission import (
    EnforcedChatTokenBound,
    WorkspaceQuotaStatus,
    admit_workspace_chat_quota,
)


from tokenflash.api.workspace_terminal_receipt import ObservedWorkerReply
from tokenflash.server.workspace_quota_dispatch import open_bound_dispatch
from tokenflash.server.organization_quota import QuotaOutcome
from tokenflash.server.workspace_quota_settlement import (
    settle_workspace_chat_quota,
    journal_workspace_chat_terminal,
    TerminalJournalOutcome,
)

STAMP = datetime(2026, 12, 16, 4, tzinfo=timezone.utc)
DAY = (STAMP.date() - date(1970, 1, 1)).days
PROMPT = "one complete test prompt"


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine(
        "postgresql+asyncpg://qa_local@127.0.0.1:55432/org_adapter_qa"
    )
    async with engine.begin() as conn:
        assert (
            await conn.exec_driver_sql("SHOW server_version_num")
        ).scalar_one() == "170012"
        await conn.run_sync(quota_metadata.drop_all)
        await conn.run_sync(quota_metadata.create_all)
        await conn.execute(
            insert(org_quota_counter),
            [
                dict(
                    org_id=4, kind="token", period=DAY, limit_units=9, charged_units=0
                ),
                dict(
                    org_id=7, kind="token", period=DAY, limit_units=99, charged_units=0
                ),
            ],
        )
    try:
        yield async_sessionmaker(engine)
    finally:
        await engine.dispose()


def pilot(consumer=4, actor=2):
    decision = WorkspaceInferenceDecision(
        actor_id=actor,
        consumer_principal_id=consumer,
        route=CanonicalRoute(40, 7),
        operation=OperationEnum.CHAT_COMPLETION,
        api_key_id=None,
    )
    target = VettedPilotTarget(
        CanonicalLocalTarget(decision, 30, 35), 31, 32, 33, 34, STAMP, STAMP
    )
    return PilotAttempt(uuid4(), uuid4(), target, "engine")


def attest(attempt):
    return EnforcedChatTokenBound(
        attempt, sha256(PROMPT.encode()).digest(), input_tokens=3, max_output_tokens=3
    )


async def authorized(_):
    return True


async def admit(db, attempt, **overrides):
    args = dict(
        enabled=True,
        attempt=attempt,
        prompt=PROMPT,
        bound=attest(attempt),
        open_session=db,
        currently_authorized=authorized,
        now=lambda: STAMP,
    )
    args.update(overrides)
    return await admit_workspace_chat_quota(**args)


async def totals(db):
    async with db() as s:
        c = org_quota_counter.c
        return dict((await s.execute(select(c.org_id, c.charged_units))).all())


@pytest.mark.asyncio
async def test_charges_shared_route_consumer_not_owner_before_return(db):
    attempt = pilot()
    verdict = await admit(db, attempt)
    assert verdict.status is WorkspaceQuotaStatus.ADMITTED
    assert verdict.reservation.org_id == 4
    assert verdict.reservation.attempt_id == attempt.operation_key.hex
    assert await totals(db) == {4: 6, 7: 0}

    retry = replace(attempt, attempt_id=uuid4())
    result = await admit(db, retry)
    assert result.status is WorkspaceQuotaStatus.REPLAY
    assert result.reservation is None
    assert (await admit(db, pilot())).status is WorkspaceQuotaStatus.EXHAUSTED
    assert await totals(db) == {4: 6, 7: 0}


@pytest.mark.asyncio
async def test_concurrent_bound_calls_cannot_both_pass(db):
    tests = await asyncio.gather(admit(db, pilot()), admit(db, pilot()))
    assert sorted(x.status for x in tests) == [
        WorkspaceQuotaStatus.ADMITTED,
        WorkspaceQuotaStatus.EXHAUSTED,
    ]
    assert await totals(db) == {4: 6, 7: 0}


@pytest.mark.asyncio
async def test_missing_attestation_or_mismatched_actual_request_never_reads_db(db):
    attempt = pilot()

    def unexpected():
        raise AssertionError("DB must not open")

    different_attempt = replace(attempt, attempt_id=uuid4())
    for override in (
        {"bound": None},
        {"bound": attest(different_attempt)},
        {"prompt": "different bytes"},
        {"bound": replace(attest(attempt), max_output_tokens=0)},
        {"enabled": False},
    ):
        result = await admit(db, attempt, open_session=unexpected, **override)
        assert result.status is WorkspaceQuotaStatus.UNAVAILABLE
        assert result.reservation is None
    assert await totals(db) == {4: 0, 7: 0}


@pytest.mark.asyncio
async def test_missing_policy_and_database_failure_are_not_exhaustion(db):
    @asynccontextmanager
    async def unavailable():
        raise OperationalError(None, None, RuntimeError("database is unavailable"))
        yield  # pragma: no cover

    for attempt, session in ((pilot(consumer=8), db), (pilot(), unavailable)):
        result = await admit(db, attempt, open_session=session)
        assert result.status is WorkspaceQuotaStatus.UNAVAILABLE
        assert result.reservation is None
    assert await totals(db) == {4: 0, 7: 0}


@pytest.mark.asyncio
async def test_revocation_distinguished_before_and_after_reservation(db):
    attempt = pilot()
    assert (await admit(db, pilot(consumer=2))).status is WorkspaceQuotaStatus.DENIED
    assert await totals(db) == {4: 0, 7: 0}

    calls = []

    async def revoked_on_recheck(check):
        calls.append(check)
        assert check is attempt
        return len(calls) == 1

    result = await admit(db, attempt, currently_authorized=revoked_on_recheck)
    assert result.status is WorkspaceQuotaStatus.DENIED
    assert result.reservation is None
    assert len(calls) == 2
    assert await totals(db) == {4: 6, 7: 0}
    assert (await admit(db, attempt)).status is WorkspaceQuotaStatus.REPLAY


@pytest.mark.asyncio
async def test_timeout_and_external_cancellation_never_return_admission(db):
    started = asyncio.Event()

    async def blocked(_):
        started.set()
        await asyncio.Event().wait()

    result = await admit(
        db, pilot(), currently_authorized=blocked, timeout_seconds=0.02
    )
    assert result.status is WorkspaceQuotaStatus.UNAVAILABLE
    started.clear()
    task = asyncio.create_task(admit(db, pilot(), currently_authorized=blocked))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await totals(db) == {4: 0, 7: 0}


@pytest.mark.asyncio
async def test_commit_success_but_exit_failure_stays_replay_only(db):
    @asynccontextmanager
    async def commit_ambiguity():
        async with db() as session:
            yield session
        raise OperationalError(None, None, RuntimeError("connection lost after commit"))

    attempt = pilot()
    uncertain = await admit(db, attempt, open_session=commit_ambiguity)
    assert uncertain.status is WorkspaceQuotaStatus.UNAVAILABLE
    assert uncertain.reservation is None
    assert await totals(db) == {4: 6, 7: 0}
    retry = replace(attempt, attempt_id=uuid4())
    assert (await admit(db, retry)).status is WorkspaceQuotaStatus.REPLAY
    assert await totals(db) == {4: 6, 7: 0}


@pytest.mark.asyncio
async def test_concurrent_retries_admit_the_logical_operation_at_most_once(db):
    initial = pilot()
    retry = replace(initial, attempt_id=uuid4())
    results = await asyncio.gather(admit(db, initial), admit(db, retry))
    assert sorted(result.status for result in results) == [
        WorkspaceQuotaStatus.ADMITTED,
        WorkspaceQuotaStatus.REPLAY,
    ]
    assert sum(result.reservation is not None for result in results) == 1
    assert await totals(db) == {4: 6, 7: 0}


@pytest.mark.asyncio
async def test_independent_reader_sees_charge_before_second_authorization(db):
    attempt = pilot()
    observed = []

    async def inspect_committed(check):
        assert check is attempt
        observed.append(await totals(db))
        return True

    assert (
        await admit(db, attempt, currently_authorized=inspect_committed)
    ).status is WorkspaceQuotaStatus.ADMITTED
    assert observed == [{4: 0, 7: 0}, {4: 6, 7: 0}]


def make_reply(attempt, *, n=1, input_tokens=3):
    body = dict(
        id="isolated-fixture-1",
        object="chat.completion",
        model=attempt.expected_engine_model,
        choices=[
            dict(
                index=0,
                finish_reason="stop",
                message=dict(role="assistant", content="Hello"),
            )
        ],
        usage=dict(
            prompt_tokens=input_tokens,
            completion_tokens=n,
            total_tokens=input_tokens + n,
        ),
    )
    return ObservedWorkerReply(
        attempt.attempt_id,
        attempt.target,
        True,
        200,
        "application/json",
        json.dumps(body).encode(),
    )


@pytest.mark.asyncio
async def test_strict_correlated_terminal_refunds_once_in_postgres(db):
    attempt = pilot()
    bound = attest(attempt)
    admission = await admit(db, attempt, bound=bound)
    assert admission.status is WorkspaceQuotaStatus.ADMITTED and await totals(db) == {
        4: 6,
        7: 0,
    }
    r = make_reply(attempt)

    async def journal(reply=r, **kw):
        args = dict(
            attempt=attempt,
            bound=bound,
            admission=admission,
            reply=reply,
            open_session=db,
            enabled=True,
        )
        args.update(kw)
        return await journal_workspace_chat_terminal(**args)

    def no_sql():
        raise AssertionError("invalid provenance must not reach SQL")

    from sqlalchemy.exc import OperationalError
    from contextlib import asynccontextmanager

    op = dict(attempt=attempt, bound=bound, admission=admission, enabled=True)

    async def settle(op=op, factory=db):
        return await settle_workspace_chat_quota(**op, open_session=factory)

    assert (
        await journal(enabled=False, open_session=no_sql)
        is TerminalJournalOutcome.NOT_RESERVED
    )
    for invalid in (
        replace(r, attempt_id=uuid4()),
        replace(r, target=pilot(consumer=7).target),
        replace(r, complete_transport=False),
        replace(r, body=r.body[:-2]),
        make_reply(attempt, n=4),
        make_reply(attempt, input_tokens=2),
        replace(r, status=503),
    ):
        assert (
            await journal(invalid, open_session=no_sql)
            is TerminalJournalOutcome.CONFLICT
        )
        assert await totals(db) == {4: 6, 7: 0}
    wrong = replace(admission, reservation=replace(admission.reservation, org_id=7))
    assert (
        await journal(admission=wrong, open_session=no_sql)
        is TerminalJournalOutcome.CONFLICT
    )

    async def revoked(_):
        return False

    assert not await open_bound_dispatch(
        **op, open_session=db, currently_authorized=revoked
    )
    assert await journal() is TerminalJournalOutcome.NO_OPEN_BINDING
    assert await settle() is QuotaOutcome.CONFLICT
    opens = await asyncio.gather(
        *(
            open_bound_dispatch(**op, open_session=db, currently_authorized=authorized)
            for _ in range(2)
        )
    )
    assert sorted(opens) == [False, True]
    assert await settle() is QuotaOutcome.CONFLICT

    @asynccontextmanager
    async def rolled_back():
        async with db() as session:

            class Proxy:
                @asynccontextmanager
                async def begin(self):
                    async with session.begin():
                        yield
                        raise OperationalError("forced rollback", None, RuntimeError())

                async def execute(self, *a, **kw):
                    return await session.execute(*a, **kw)

            yield Proxy()

    assert (
        await journal(open_session=rolled_back)
        is TerminalJournalOutcome.STORAGE_UNCERTAIN
    )
    assert await settle() is QuotaOutcome.CONFLICT and await totals(db) == {4: 6, 7: 0}
    both = await asyncio.gather(journal(), journal())
    assert sorted(both) == [
        TerminalJournalOutcome.RECORDED,
        TerminalJournalOutcome.REPLAY,
    ]
    assert await journal(make_reply(attempt, n=2)) is TerminalJournalOutcome.CONFLICT
    assert (
        await journal(replace(r, body=r.body + b" ")) is TerminalJournalOutcome.CONFLICT
    )
    assert await totals(db) == {4: 6, 7: 0}
    assert await settle(factory=rolled_back) is QuotaOutcome.CONFLICT
    assert await totals(db) == {4: 6, 7: 0}
    assert not await open_bound_dispatch(
        **op, open_session=db, currently_authorized=revoked
    )
    # Restart-like fresh DTOs and sessions; no response is provided to settlement.
    restored = replace(attempt)
    resumed = dict(
        op, attempt=restored, bound=attest(restored), admission=replace(admission)
    )
    both = await asyncio.gather(settle(resumed), settle(resumed))
    assert sorted(both) == [
        QuotaOutcome.RECONCILED,
        QuotaOutcome.REPLAY,
    ] and await totals(db) == {4: 4, 7: 0}
    assert await journal(make_reply(attempt, n=2)) is TerminalJournalOutcome.CONFLICT
    assert await totals(db) == {4: 4, 7: 0}
    print(
        "PG_TERMINAL_CONTRACT refunded=2 reconciled=1 replay=1 wrong_input_unknown_unchanged=yes",
        flush=True,
    )


@pytest.mark.asyncio
async def test_actual_llama_worker_final_settlement(db):
    import os
    import pathlib
    import subprocess
    import httpx
    from sqlalchemy import update

    state = pathlib.Path('/state')
    sock = str(state / 'org-settle.sock')
    env = {
        **os.environ,
        'LD_LIBRARY_PATH': '/engine',
        'OMP_NUM_THREADS': '2',
        'OPENBLAS_NUM_THREADS': '2',
    }
    cmd = [
        '/engine/llama-server',
        '-m',
        '/model.gguf',
        '--host',
        sock,
        '--alias',
        'quota-fixture',
        '-ngl',
        '0',
        '-t',
        '2',
        '-c',
        '1024',
        '-np',
        '1',
        '--no-webui',
        '--offline',
    ]
    with (state / 'llama.log').open('wb') as fd:
        p = subprocess.Popen(
            cmd, env=env, stdout=fd, stderr=subprocess.STDOUT, start_new_session=True
        )
    try:
        with httpx.Client(
            transport=httpx.HTTPTransport(uds=sock, retries=0),
            base_url='http://cpu-worker',
            timeout=30,
            trust_env=False,
        ) as c:
            for _ in range(100):
                assert p.poll() is None
                try:
                    if c.get('/health', timeout=1).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.25)
            else:
                raise RuntimeError('worker did not start')

            def post(path, body):
                r = c.post(path, json=body)
                r.raise_for_status()
                return r

            messages = [
                {
                    'role': 'user',
                    'content': 'Count from one to twenty without commentary.',
                }
            ]
            template = {
                'messages': messages,
                'chat_template_kwargs': {'enable_thinking': False},
            }
            rendered = post('/apply-template', template).json()['prompt']
            tokens = post(
                '/tokenize',
                {'content': rendered, 'add_special': True, 'parse_special': True},
            ).json()['tokens']
            assert tokens
            cap = 32
            async with db.begin() as s:
                await s.execute(
                    update(org_quota_counter)
                    .where(org_quota_counter.c.org_id == 4)
                    .values(limit_units=len(tokens) + cap)
                )
            attempt = replace(pilot(), expected_engine_model='quota-fixture')
            bound = EnforcedChatTokenBound(
                attempt, sha256(rendered.encode()).digest(), len(tokens), cap
            )
            admission = await admit(db, attempt, prompt=rendered, bound=bound)
            assert admission.status is WorkspaceQuotaStatus.ADMITTED and await totals(
                db
            ) == {4: len(tokens) + cap, 7: 0}
            op = dict(
                attempt=attempt,
                bound=bound,
                admission=admission,
                open_session=db,
                enabled=True,
            )
            assert await open_bound_dispatch(**op, currently_authorized=authorized)
            raw = post(
                '/v1/chat/completions',
                dict(
                    model='quota-fixture',
                    **template,
                    max_tokens=cap,
                    temperature=0,
                    stream=False,
                ),
            )
            actual = raw.json()
            shape = actual['choices'][0]['message']
            print(
                'CPU_REPLY_SHAPE',
                {
                    'object': actual.get('object'),
                    'model': actual.get('model'),
                    'finish': actual['choices'][0].get('finish_reason'),
                    'content_len': len(shape.get('content') or ''),
                    'reasoning_len': len(shape.get('reasoning_content') or ''),
                },
                flush=True,
            )
            reply = ObservedWorkerReply(
                attempt.attempt_id,
                attempt.target,
                True,
                raw.status_code,
                raw.headers['content-type'],
                raw.content,
            )
            assert (
                await journal_workspace_chat_terminal(**op, reply=reply)
                is TerminalJournalOutcome.RECORDED
            )
            # Restart PostgreSQL after durable commit, before reconciliation.
            # Reopen fresh connections and never hand settlement the raw HTTP body.
            await db.kw["bind"].dispose()
            pgctl = '/usr/lib/postgresql/17/bin/pg_ctl'
            subprocess.run(
                [
                    pgctl,
                    '-D',
                    '/state/pg',
                    '-m',
                    'immediate',
                    '-w',
                    'restart',
                    '-o',
                    '-k /state/pgsock -p 55432 -h 127.0.0.1',
                    '-l',
                    '/state/pg.log',
                ],
                check=True,
                timeout=30,
            )
            assert await totals(db) == {4: len(tokens) + cap, 7: 0}
            out = await settle_workspace_chat_quota(**op)
            assert await settle_workspace_chat_quota(**op) is QuotaOutcome.REPLAY
            print(
                'REAL_WORKER_TERMINAL',
                {
                    'attested': len(tokens),
                    'cap': cap,
                    'actual': actual['usage'],
                    'outcome': out.value,
                },
                flush=True,
            )
            assert out is QuotaOutcome.RECONCILED
            assert 0 < actual['usage']['completion_tokens'] <= cap and actual['usage'][
                'prompt_tokens'
            ] == len(tokens)
            assert await totals(db) == {4: actual['usage']['total_tokens'], 7: 0}
    finally:
        p.terminate()
        try:
            p.wait(timeout=6)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=3)


@pytest.mark.asyncio
async def test_reconstructed_attempt_and_changed_bound_cannot_settle(db):
    from tokenflash.server.organization_quota import org_quota_dispatch_binding
    from sqlalchemy import delete

    attempt = pilot()
    bound = attest(attempt)
    admission = await admit(db, attempt, bound=bound)
    opened = await open_bound_dispatch(
        attempt=attempt,
        bound=bound,
        admission=admission,
        open_session=db,
        currently_authorized=authorized,
        enabled=True,
    )
    assert opened
    # Even if someone reconstructs a matching ADMITTED DTO for the stable key,
    # the physical attempt, target and exact token bound are durable.
    retry = replace(attempt, attempt_id=uuid4())
    changed_target = replace(attempt, target=replace(attempt.target, worker_id=99))
    candidates = [
        (retry, attest(retry)),
        (changed_target, attest(changed_target)),
        (attempt, replace(bound, prompt_digest=b"x" * 32)),
        (attempt, replace(bound, input_tokens=2, max_output_tokens=4)),
    ]
    for a, b in candidates:
        assert not await open_bound_dispatch(
            attempt=a,
            bound=b,
            admission=admission,
            open_session=db,
            currently_authorized=authorized,
            enabled=True,
        )
        assert (
            await journal_workspace_chat_terminal(
                attempt=a,
                bound=b,
                admission=admission,
                reply=make_reply(a, input_tokens=b.input_tokens),
                open_session=db,
                enabled=True,
            )
            is TerminalJournalOutcome.NO_OPEN_BINDING
        )
        assert await totals(db) == {4: 6, 7: 0}
    moved = replace(
        admission,
        reservation=replace(
            admission.reservation, period=admission.reservation.period + 1
        ),
    )
    assert (
        await journal_workspace_chat_terminal(
            attempt=attempt,
            bound=bound,
            admission=moved,
            reply=make_reply(attempt),
            open_session=db,
            enabled=True,
        )
        is TerminalJournalOutcome.NO_OPEN_BINDING
    )
    # Exact same persisted binding survives a separately reconstructed process DTO.
    exact = replace(attempt)
    op = dict(
        attempt=exact,
        bound=attest(exact),
        admission=admission,
        open_session=db,
        enabled=True,
    )
    assert (
        await journal_workspace_chat_terminal(**op, reply=make_reply(exact))
        is TerminalJournalOutcome.RECORDED
    )
    assert await settle_workspace_chat_quota(**op) is QuotaOutcome.RECONCILED
    assert await totals(db) == {4: 4, 7: 0}
    async with db.begin() as session:
        await session.execute(delete(org_quota_dispatch_binding))
    assert await settle_workspace_chat_quota(**op) is QuotaOutcome.CONFLICT
    assert await totals(db) == {4: 4, 7: 0}


@pytest.mark.asyncio
async def test_concurrent_different_terminal_bodies_first_only(db):
    from tokenflash.server.organization_quota import org_quota_dispatch_binding
    from sqlalchemy import select

    attempt = pilot()
    bound = attest(attempt)
    admission = await admit(db, attempt, bound=bound)
    op = dict(
        attempt=attempt, bound=bound, admission=admission, open_session=db, enabled=True
    )
    assert await open_bound_dispatch(**op, currently_authorized=authorized)
    a, b = make_reply(attempt), make_reply(attempt, n=2)
    results = await asyncio.gather(
        *(journal_workspace_chat_terminal(**op, reply=r) for r in (a, b))
    )
    assert sorted(results) == [
        TerminalJournalOutcome.CONFLICT,
        TerminalJournalOutcome.RECORDED,
    ]
    i = results.index(TerminalJournalOutcome.RECORDED)
    async with db() as session:
        row = (await session.execute(select(org_quota_dispatch_binding))).one()
    assert (
        row.terminal_digest,
        row.terminal_input_units,
        row.terminal_output_units,
    ) == (sha256((a, b)[i].body).hexdigest(), 3, i + 1)
    assert await settle_workspace_chat_quota(**op) is QuotaOutcome.RECONCILED
    assert await totals(db) == {4: 4 + i, 7: 0}


@pytest.mark.asyncio
async def test_native_worker_http_actual_llama_terminal(db):
    import os
    import pathlib
    import socket
    import subprocess
    from tokenflash.schemas.models import ModelInstance
    from tokenflash.schemas.workers import Worker
    from tokenflash.server.workspace_native_receipt import (
        dispatch_workspace_native_terminal,
    )
    import httpx
    from sqlalchemy import update

    state = pathlib.Path('/state')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    env = {
        **os.environ,
        'LD_LIBRARY_PATH': '/engine',
        'OMP_NUM_THREADS': '2',
        'OPENBLAS_NUM_THREADS': '2',
    }
    cmd = [
        '/engine/llama-server',
        '-m',
        '/model.gguf',
        '--host',
        '127.0.0.1',
        '--port',
        str(port),
        '--alias',
        'quota-fixture',
        '-ngl',
        '0',
        '-t',
        '2',
        '-c',
        '1024',
        '-np',
        '1',
        '--no-webui',
        '--offline',
    ]
    with (state / 'llama.log').open('wb') as fd:
        p = subprocess.Popen(
            cmd, env=env, stdout=fd, stderr=subprocess.STDOUT, start_new_session=True
        )
    try:
        with httpx.Client(
            base_url=f'http://127.0.0.1:{port}', timeout=30, trust_env=False
        ) as c:
            for _ in range(100):
                assert p.poll() is None
                try:
                    if c.get('/health', timeout=1).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.25)
            else:
                raise RuntimeError('worker did not start')

            def post(path, body):
                r = c.post(path, json=body)
                r.raise_for_status()
                return r

            messages = [
                {
                    'role': 'user',
                    'content': 'Count from one to twenty without commentary.',
                }
            ]
            template = {
                'messages': messages,
                'chat_template_kwargs': {'enable_thinking': False},
            }
            rendered = post('/apply-template', template).json()['prompt']
            tokens = post(
                '/tokenize',
                {'content': rendered, 'add_special': True, 'parse_special': True},
            ).json()['tokens']
            assert tokens
            cap = 32
            async with db.begin() as s:
                await s.execute(
                    update(org_quota_counter)
                    .where(org_quota_counter.c.org_id == 4)
                    .values(limit_units=len(tokens) + cap)
                )
            attempt = replace(pilot(), expected_engine_model='quota-fixture')
            raw_body = json.dumps(
                dict(
                    model='quota-fixture',
                    **template,
                    max_tokens=cap,
                    temperature=0,
                    stream=False,
                )
            ).encode()
            bound = EnforcedChatTokenBound(
                attempt,
                sha256(rendered.encode()).digest(),
                len(tokens),
                cap,
                sha256(raw_body).digest(),
            )
            admission = await admit(db, attempt, prompt=rendered, bound=bound)
            held = len(tokens) + cap
            assert admission.status is WorkspaceQuotaStatus.ADMITTED and await totals(
                db
            ) == {4: held, 7: 0}
            op = dict(
                attempt=attempt,
                bound=bound,
                admission=admission,
                open_session=db,
                enabled=True,
            )
            target = attempt.target
            worker = Worker(
                id=target.worker_id,
                cluster_id=target.cluster_id,
                system_principal_id=target.worker_principal_id,
                ip='127.0.0.1',
                port=port,
                token='isolated-worker-only',
            )
            instance = ModelInstance(
                id=target.model_instance_id,
                worker_id=target.worker_id,
                cluster_id=target.cluster_id,
                model_id=target.active_target.model_id,
            )
            calls = []

            async def fresh(a):
                calls.append(a)
                return a is attempt

            args = dict(
                op, worker=worker, instance=instance, currently_authorized=fresh
            )
            assert (
                await dispatch_workspace_native_terminal(
                    **dict(args, enabled=False),
                    prepared_body=raw_body,
                )
                is TerminalJournalOutcome.CONFLICT
            )
            assert (
                await dispatch_workspace_native_terminal(
                    **args, prepared_body=raw_body + b" "
                )
                is TerminalJournalOutcome.CONFLICT
            )
            different = worker.model_copy(update={"id": worker.id + 1})
            assert (
                await dispatch_workspace_native_terminal(
                    **dict(args, worker=different), prepared_body=raw_body
                )
                is TerminalJournalOutcome.CONFLICT
            )
            assert not calls

            async def revoked(_):
                return False

            assert (
                await dispatch_workspace_native_terminal(
                    **dict(args, currently_authorized=revoked), prepared_body=raw_body
                )
                is TerminalJournalOutcome.NO_OPEN_BINDING
            )
            assert (
                await dispatch_workspace_native_terminal(**args, prepared_body=raw_body)
                is TerminalJournalOutcome.RECORDED
            )
            assert (
                await dispatch_workspace_native_terminal(**args, prepared_body=raw_body)
                is TerminalJournalOutcome.NO_OPEN_BINDING
            )
            assert len(calls) == 2
            assert await settle_workspace_chat_quota(**op) is QuotaOutcome.RECONCILED
            assert await settle_workspace_chat_quota(**op) is QuotaOutcome.REPLAY
            assert await totals(db) == {4: held, 7: 0}
            print(
                f"NATIVE_WORKER_HTTP_JOURNAL held={held} bound_input={len(tokens)} consumer_only=yes",
                flush=True,
            )
    finally:
        p.terminate()
        try:
            p.wait(timeout=6)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=3)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    ["redirect", "truncated", "oversize", "unframed", "encoded", "valid-chunked"],
)
async def test_native_worker_http_bounded_transport(mode):
    from tokenflash.server.worker_request import read_worker_terminal_json
    from tokenflash.schemas.workers import Worker
    import aiohttp

    requests = []
    payload = b'{}'

    async def receiver(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        requests.append(head.splitlines()[0])
        outcomes = {
            'redirect': b'302 Found\r\nLocation: /unexpected\r\nContent-Length: 0\r\n\r\n',
            'truncated': b'200 OK\r\nContent-Type: application/json\r\nContent-Length: 25\r\n\r\n{}',
            'oversize': b'200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n11\r\n0123456789abcdefg\r\n0\r\n\r\n',
            'unframed': b'200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n{}',
            'encoded': b'200 OK\r\nContent-Type: application/json\r\nContent-Encoding: gzip\r\nContent-Length: 2\r\n\r\n{}',
            'valid-chunked': b'200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n',
        }
        writer.write(b'HTTP/1.1 ' + outcomes[mode])
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    async with await asyncio.start_server(receiver, '127.0.0.1', 0) as server:
        port = server.sockets[0].getsockname()[1]
        worker = Worker(id=31, ip='127.0.0.1', port=port, token='isolated-worker-only')
        async with aiohttp.ClientSession(trust_env=False) as client:
            call = read_worker_terminal_json(
                worker=worker,
                data=payload,
                headers={},
                no_proxy_client=client,
                timeout=aiohttp.ClientTimeout(total=3),
                max_response_bytes=16,
            )
            if mode == 'valid-chunked':
                assert await call == ('application/json', payload)
            else:
                with pytest.raises(aiohttp.ClientError):
                    await call
        assert requests == [b'POST /v1/chat/completions HTTP/1.1']
