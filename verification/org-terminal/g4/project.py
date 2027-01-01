"""Drive real local engine transport, durable journal and SQL projection only."""

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
import json
import os
import socket
import subprocess

import httpx
from sqlalchemy import insert, select, text, func
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tokenflash.api.workspace_inference import (
    CanonicalRoute,
    WorkspaceInferenceDecision,
)
from tokenflash.api.workspace_target_lookup import CanonicalLocalTarget
from tokenflash.api.workspace_worker_binding import VettedPilotTarget
from tokenflash.api.workspace_terminal_receipt import PilotAttempt, ObservedWorkerReply
from tokenflash.schemas.model_usage import OperationEnum
from tokenflash.schemas.model_usage_details import ModelUsageDetails
from tokenflash.server.organization_quota import (
    quota_metadata,
    org_quota_counter,
    org_quota_reservation,
    org_quota_native_detail,
)
from tokenflash.server.workspace_quota_admission import (
    EnforcedChatTokenBound,
    WorkspaceQuotaStatus,
    admit_workspace_chat_quota,
)
from tokenflash.server.workspace_quota_dispatch import open_bound_dispatch
from tokenflash.server.workspace_quota_settlement import (
    journal_workspace_chat_terminal,
    TerminalJournalOutcome,
)
from tokenflash.server.workspace_native_detail import (
    project_workspace_native_detail,
    NativeDetailStatus,
)


async def main():
    facts = json.loads(Path("/state/facts.json").read_text())
    actor = facts["users"]["native-consuming-member"]
    consumer, producer, route = (facts[x] for x in ("consumer", "producer", "route"))
    db_engine = create_async_engine(
        "postgresql+asyncpg://qa_local@127.0.0.1:55432/pair_cli"
    )
    db = async_sessionmaker(db_engine)

    def now():
        return datetime.now(timezone.utc)

    day = (now().date() - datetime(1970, 1, 1, tzinfo=timezone.utc).date()).days
    async with db_engine.begin() as conn:
        await conn.run_sync(quota_metadata.create_all)
        await conn.execute(
            insert(org_quota_counter),
            [
                dict(
                    org_id=consumer,
                    kind="token",
                    period=day,
                    limit_units=100,
                    charged_units=0,
                ),
                dict(
                    org_id=producer,
                    kind="token",
                    period=day,
                    limit_units=100,
                    charged_units=0,
                ),
            ],
        )
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {
        **os.environ,
        "LD_LIBRARY_PATH": "/engine",
        "OMP_NUM_THREADS": "2",
        "OPENBLAS_NUM_THREADS": "2",
    }
    argv = [
        "/engine/llama-server",
        "-m",
        "/model.gguf",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--alias",
        "native-usage-pilot",
        "-ngl",
        "0",
        "-t",
        "2",
        "-c",
        "1024",
        "-np",
        "1",
        "--no-webui",
        "--offline",
    ]
    with Path("/state/llama.log").open("wb") as fd:
        engine = subprocess.Popen(argv, env=env, stdout=fd, stderr=subprocess.STDOUT)
    try:
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30
        ) as c:
            for _ in range(120):
                assert engine.poll() is None
                try:
                    if (await c.get("/health", timeout=1)).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                await asyncio.sleep(0.25)
            else:
                raise AssertionError("engine not ready")
            msgs = [
                {
                    "role": "user",
                    "content": "Reply with exactly the word Hello, no punctuation.",
                }
            ]
            template = {
                "messages": msgs,
                "chat_template_kwargs": {"enable_thinking": False},
            }
            p = (
                (await c.post("/apply-template", json=template))
                .raise_for_status()
                .json()["prompt"]
            )
            ids = (
                (
                    await c.post(
                        "/tokenize",
                        json={"content": p, "add_special": True, "parse_special": True},
                    )
                )
                .raise_for_status()
                .json()["tokens"]
            )
            # Recorded identities are from supported management fixture rows.
            # Model/worker placement below is test provenance, not a real
            # enrolled Worker. Do not call this fixture user dispatch.
            d = WorkspaceInferenceDecision(
                actor,
                consumer,
                CanonicalRoute(route, producer),
                OperationEnum.CHAT_COMPLETION,
                None,
            )
            target = VettedPilotTarget(
                CanonicalLocalTarget(d, 6001, 6002),
                6003,
                6004,
                6005,
                6006,
                now(),
                now(),
            )
            attempt = PilotAttempt(uuid4(), uuid4(), target, "native-usage-pilot")
            body = json.dumps(
                dict(
                    model=attempt.expected_engine_model,
                    **template,
                    max_tokens=32,
                    temperature=0,
                    stream=False,
                )
            ).encode()
            bound = EnforcedChatTokenBound(
                attempt,
                sha256(p.encode()).digest(),
                len(ids),
                32,
                sha256(body).digest(),
            )

            async def fixture_authority(a):
                return a is attempt

            admission = await admit_workspace_chat_quota(
                attempt=attempt,
                prompt=p,
                bound=bound,
                open_session=db,
                currently_authorized=fixture_authority,
                now=now,
                enabled=True,
            )
            assert admission.status is WorkspaceQuotaStatus.ADMITTED
            op = dict(
                attempt=attempt,
                bound=bound,
                admission=admission,
                open_session=db,
                enabled=True,
            )
            assert (
                await project_workspace_native_detail(**dict(op, enabled=False))
            ).status is NativeDetailStatus.NOT_RESERVED
            assert (
                await project_workspace_native_detail(**op)
            ).status is NativeDetailStatus.CONFLICT
            assert await open_bound_dispatch(
                **op, currently_authorized=fixture_authority
            )
            raw = (
                await c.post(
                    "/v1/chat/completions",
                    content=body,
                    headers={"Content-Type": "application/json"},
                )
            ).raise_for_status()
            actual = raw.json()
            reply = ObservedWorkerReply(
                attempt.attempt_id,
                target,
                True,
                raw.status_code,
                raw.headers["content-type"],
                raw.content,
            )
            assert (
                await journal_workspace_chat_terminal(**op, reply=reply)
                is TerminalJournalOutcome.RECORDED
            )
        request_id = "workspace-" + attempt.operation_key.hex
        detail = ModelUsageDetails.__table__

        async def fresh_db_state():
            async with db() as s:
                r = (
                    await s.execute(
                        select(org_quota_reservation.c.final_units).where(
                            org_quota_reservation.c.attempt_id
                            == attempt.operation_key.hex
                        )
                    )
                ).scalar_one()
                count = (
                    await s.execute(
                        select(func.count())
                        .select_from(detail)
                        .where(detail.c.request_id == request_id)
                    )
                ).scalar_one()
                markers = (
                    await s.execute(
                        select(func.count()).select_from(org_quota_native_detail)
                    )
                ).scalar_one()
                charges = dict(
                    (
                        await s.execute(
                            select(
                                org_quota_counter.c.org_id,
                                org_quota_counter.c.charged_units,
                            )
                        )
                    ).all()
                )
                return r, count, markers, charges

        async with db_engine.begin() as cn:
            await cn.execute(
                text(
                    "ALTER TABLE model_usage_details ADD CONSTRAINT qa_reject_workspace CHECK (request_id NOT LIKE 'workspace-%')"
                )
            )
        assert (
            await project_workspace_native_detail(**op)
        ).status is NativeDetailStatus.STORAGE_UNCERTAIN
        assert await fresh_db_state() == (
            None,
            0,
            0,
            {consumer: len(ids) + 32, producer: 0},
        )
        async with db_engine.begin() as cn:
            await cn.execute(
                text(
                    "ALTER TABLE model_usage_details DROP CONSTRAINT qa_reject_workspace"
                )
            )
        changed = replace(attempt, attempt_id=uuid4())
        assert (
            await project_workspace_native_detail(
                **dict(op, attempt=changed, bound=replace(bound, attempt=changed))
            )
        ).status is NativeDetailStatus.CONFLICT
        results = await asyncio.gather(
            *(project_workspace_native_detail(**op) for _ in range(5))
        )
        assert sum(r.status is NativeDetailStatus.WRITTEN for r in results) == 1
        assert sum(r.status is NativeDetailStatus.REPLAY for r in results) == 4
        detail_id = results[0].detail_id
        assert detail_id and all(x.detail_id == detail_id for x in results)
        async with db() as s:
            row = (
                await s.execute(select(detail).where(detail.c.id == detail_id))
            ).one()
            assert (
                row.user_id,
                row.consumer_principal_id,
                row.owner_principal_id,
                row.model_route_id,
            ) == (actor, consumer, producer, route)
            assert (
                row.upstream_response_id == actual["id"]
                and row.completed
                and row.status_code == 200
            )
        expected = actual["usage"]
        used = expected["total_tokens"]
        assert (
            expected["prompt_tokens"] == len(ids)
            and expected["completion_tokens"] <= 32
        )
        assert await fresh_db_state() == (used, 1, 1, {consumer: used, producer: 0})
        await db_engine.dispose()
        # A committed native audit and the claim survive an actual local PG
        # immediate shutdown and WAL recovery, not only opening a new session.
        subprocess.run(
            [
                "/usr/lib/postgresql/17/bin/pg_ctl",
                "-D",
                "/state/pg",
                "-m",
                "immediate",
                "-w",
                "restart",
                "-o",
                "-k /state/pgsock -p 55432 -h 127.0.0.1",
                "-l",
                "/state/pg.log",
            ],
            check=True,
            timeout=30,
        )
        assert (
            await project_workspace_native_detail(**op)
        ).status is NativeDetailStatus.REPLAY
        assert await fresh_db_state() == (used, 1, 1, {consumer: used, producer: 0})
        Path("/state/expected.json").write_text(
            json.dumps(
                dict(
                    facts,
                    detail_id=detail_id,
                    request_id=request_id,
                    upstream_id=actual["id"],
                    prompt_tokens=expected["prompt_tokens"],
                    completion_tokens=expected["completion_tokens"],
                )
            )
        )
        print(
            "REAL_ATOMIC_NATIVE_DETAIL",
            dict(
                used=used,
                held=len(ids) + 32,
                output=expected["completion_tokens"],
                writes=1,
                replays=4,
                pg_constraint_rollback=True,
                pg_wal_restart=True,
            ),
            flush=True,
        )
    finally:
        engine.terminate()
        try:
            engine.wait(timeout=6)
        except subprocess.TimeoutExpired:
            engine.kill()
            engine.wait(timeout=3)
        await db_engine.dispose()


asyncio.run(main())
