import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from gpustack.api.workspace_inference import CanonicalRoute, WorkspaceInferenceDecision
from gpustack.api.workspace_target_lookup import CanonicalLocalTarget
from gpustack.api.workspace_worker_binding import VettedPilotTarget
from gpustack.api.workspace_terminal_receipt import PilotAttempt, ObservedWorkerReply
import json
from gpustack.server.workspace_quota_settlement import (
    journal_workspace_chat_terminal,
    TerminalJournalOutcome,
)
from gpustack.schemas.model_usage import OperationEnum
from gpustack.server.organization_quota import (
    org_quota_counter,
    org_quota_dispatch_binding,
    org_quota_reservation,
    quota_metadata,
    QuotaKind,
    QuotaOutcome,
    QuotaRequest,
    reserve_organization_quota,
)
from gpustack.server.workspace_quota_admission import (
    EnforcedChatTokenBound,
    WorkspaceQuotaStatus,
    admit_workspace_chat_quota,
)
from gpustack.server.workspace_quota_dispatch import open_bound_dispatch
from gpustack.server.workspace_quota_recovery import (
    RecoveryState,
    cancel_unopened_workspace_reservation,
)


def now():
    return datetime.now(timezone.utc)


async def main():
    engine = create_async_engine(
        "postgresql+asyncpg://qa_local@127.0.0.1:55432/pair_cli"
    )
    db = async_sessionmaker(engine)
    async with engine.begin() as c:
        await c.run_sync(quota_metadata.create_all)
    day = (now().date() - datetime(1970, 1, 1, tzinfo=timezone.utc).date()).days

    async def permit(_a):
        return True

    async def hold(org):
        async with db.begin() as c:
            await c.execute(
                insert(org_quota_counter).values(
                    org_id=org,
                    kind="token",
                    period=day,
                    limit_units=100,
                    charged_units=0,
                )
            )
        decision = WorkspaceInferenceDecision(
            1, org, CanonicalRoute(3, 4), OperationEnum.CHAT_COMPLETION, None
        )
        target = VettedPilotTarget(
            CanonicalLocalTarget(decision, 5, 6), 7, 8, 9, 10, now(), now()
        )
        attempt = PilotAttempt(uuid4(), uuid4(), target, "g7-recovery-test")
        bound = EnforcedChatTokenBound(
            attempt, sha256(b"test").digest(), 10, 20, sha256(b"body").digest()
        )
        admission = await admit_workspace_chat_quota(
            attempt=attempt,
            prompt="test",
            bound=bound,
            open_session=db,
            currently_authorized=permit,
            now=now,
            enabled=True,
        )
        assert admission.status is WorkspaceQuotaStatus.ADMITTED
        return dict(
            attempt=attempt,
            bound=bound,
            admission=admission,
            open_session=db,
            enabled=True,
        )

    async def state(org):
        async with db() as s:
            c = (
                await s.execute(
                    select(org_quota_counter).where(org_quota_counter.c.org_id == org)
                )
            ).one_or_none()
            q = (
                await s.execute(
                    select(org_quota_reservation).where(
                        org_quota_reservation.c.org_id == org
                    )
                )
            ).one()
            b = (
                await s.execute(
                    select(org_quota_dispatch_binding).where(
                        org_quota_dispatch_binding.c.org_id == org
                    )
                )
            ).one()
            return (
                c.charged_units if c else None,
                q.final_units,
                b.opened,
                b.cancelled_before_open,
            )

    a = await hold(101)
    assert (
        await cancel_unopened_workspace_reservation(**dict(a, enabled=False))
        is RecoveryState.NOT_CONFIGURED
    )
    assert await cancel_unopened_workspace_reservation(**a) is RecoveryState.RELEASED
    assert (
        await cancel_unopened_workspace_reservation(**a)
        is RecoveryState.ALREADY_RELEASED
    )
    assert not await open_bound_dispatch(**a, currently_authorized=permit)
    assert await state(101) == (0, 0, False, True)

    b = await hold(102)
    assert await open_bound_dispatch(**b, currently_authorized=permit)
    assert (
        await cancel_unopened_workspace_reservation(**b) is RecoveryState.OPEN_UNCERTAIN
    )
    assert await state(102) == (30, None, True, False)
    assert not await open_bound_dispatch(**b, currently_authorized=permit)

    c = await hold(103)
    async with db.begin() as s:
        await s.execute(
            delete(org_quota_counter).where(org_quota_counter.c.org_id == 103)
        )
    assert await cancel_unopened_workspace_reservation(**c) is RecoveryState.NOT_PROVEN
    assert await state(103) == (None, None, False, False)

    d = await hold(104)
    assert (
        await cancel_unopened_workspace_reservation(
            **dict(d, bound=replace(d["bound"], input_tokens=11))
        )
        is RecoveryState.NOT_PROVEN
    )
    assert await state(104) == (30, None, False, False)

    e = await hold(105)
    async with db.begin() as s:
        tomorrow = QuotaRequest(105, QuotaKind.TOKEN, day + 1, uuid4().hex, 7)
        assert await reserve_organization_quota(s, tomorrow) is QuotaOutcome.RESERVED
    assert await cancel_unopened_workspace_reservation(**e) is RecoveryState.RELEASED
    async with db() as s:
        updated = (
            await s.execute(
                select(org_quota_counter).where(org_quota_counter.c.org_id == 105)
            )
        ).one()
        assert updated.period == day + 1 and updated.charged_units == 7

    f = await hold(106)
    assert await open_bound_dispatch(**f, currently_authorized=permit)
    x = f["attempt"]
    raw = json.dumps(
        {
            "id": "test-terminal-case",
            "model": "g7-recovery-test",
            "object": "chat.completion",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "Hello"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        }
    ).encode()
    reply = ObservedWorkerReply(
        x.attempt_id, x.target, True, 200, "application/json", raw
    )
    assert (
        await journal_workspace_chat_terminal(**f, reply=reply)
        is TerminalJournalOutcome.RECORDED
    )
    assert (
        await cancel_unopened_workspace_reservation(**f)
        is RecoveryState.TERMINAL_CAN_SETTLE
    )
    assert await state(106) == (30, None, True, False)

    opened_won = 0
    for org in range(200, 216):
        saved = await hold(org)
        waiting = asyncio.Event()

        async def cancel(waiting=waiting, saved=saved):
            await waiting.wait()
            return await cancel_unopened_workspace_reservation(**saved)

        async def dispatch(waiting=waiting, saved=saved):
            await waiting.wait()
            return await open_bound_dispatch(**saved, currently_authorized=permit)

        ordered = [cancel(), dispatch()] if org % 2 else [dispatch(), cancel()]
        tasks = [asyncio.create_task(x) for x in ordered]
        waiting.set()
        out = await asyncio.gather(*tasks)
        statuses = [x for x in out if isinstance(x, RecoveryState)]
        opens = [x for x in out if type(x) is bool]
        if opens == [True]:
            opened_won += 1
            assert statuses == [RecoveryState.OPEN_UNCERTAIN] and await state(org) == (
                30,
                None,
                True,
                False,
            )
        else:
            assert opens == [False] and statuses == [RecoveryState.RELEASED]
            assert await state(org) == (0, 0, False, True)
    print(
        f"REAL_POSTGRES_NATIVE_RECOVERY 16_races_all_exclusive=yes open_won={opened_won} cancel_won={16 - opened_won} no_fake_usage=yes no_reopen=yes rollback_fence_restored=yes cross_utc_day_counter_unchanged=yes known_terminal_not_cancelled=yes",
        flush=True,
    )
    await engine.dispose()


asyncio.run(main())
