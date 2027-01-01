"""Run CPU response through stock TokenFlash authenticated Worker tunnel on isolated PG."""

import asyncio
import json
import socket
import subprocess
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import h11
import httpx
import os
from pathlib import Path
from uuid import UUID, uuid4
import uvicorn

from tokenflash.api.auth import BearerTokenAuthenticator
from tokenflash.config.config import Config, set_global_config
from tokenflash.logging import setup_logging
from tokenflash.server.app import create_app
from tokenflash.server.db import async_session
from tokenflash.server.init_db import connect_db
from tokenflash.schemas.workers import Worker
from tokenflash.server.workspace_worker_tunnel import BoundWorkspaceTunnel
from tokenflash.websocket_proxy.message_client import MessageClient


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


async def read_chat_reply(tunnel, body):
    codec = h11.Connection(h11.CLIENT)
    await tunnel.write(
        codec.send(
            h11.Request(
                method="POST",
                target="/v1/chat/completions",
                headers=[
                    ("Host", "localhost"),
                    ("Content-Type", "application/json"),
                    ("Connection", "close"),
                    ("Content-Length", str(len(body))),
                ],
            )
        )
        + codec.send(h11.Data(data=body))
        + codec.send(h11.EndOfMessage())
    )
    response = None
    payload = bytearray()
    while True:
        event = codec.next_event()
        if event is h11.NEED_DATA:
            codec.receive_data(await tunnel.read(65536, timeout=15))
        elif isinstance(event, h11.Response):
            response = event
        elif isinstance(event, h11.Data):
            payload.extend(event.data)
            assert len(payload) <= 262144
        elif isinstance(event, h11.EndOfMessage):
            break
        else:
            raise AssertionError(f"incomplete response: {type(event)}")
    assert response.status_code == 200
    return response, payload


@asynccontextmanager
async def live_worker(producer):
    setup_logging()
    cfg = Config(
        data_dir="/state/appstate",
        port=55659,
        api_port=55659,
        advertise_address="127.0.0.1",
        gateway_mode="disabled",
        disable_worker=True,
        disable_metrics=True,
        disable_builtin_observability=True,
        disable_update_check=True,
        disable_usage_ingest=True,
        disable_tracing=True,
        database_url="postgresql://qa_local@127.0.0.1:55432/pair_cli",
    )
    set_global_config(cfg)
    await connect_db(cfg.get_database_url())
    app = create_app(cfg)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=55659, log_level="warning")
    )
    serve = asyncio.create_task(server.serve())
    pending = []

    async def wait_registration(handler, worker_id, *, after=0):
        for _ in range(160):
            result = await handler.local_client_connection(worker_id)
            if result is not None and result.generation > after:
                return result
            await asyncio.sleep(0.05)
        raise AssertionError("Worker did not establish an authenticated tunnel")

    try:
        for _ in range(160):
            if server.started:
                break
            assert not serve.done()
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("no server")
        url = "http://127.0.0.1:55659"
        async with httpx.AsyncClient(base_url=url, trust_env=False, timeout=15) as c:
            (
                await c.post(
                    "/auth/login",
                    data=dict(
                        username="admin",
                        password=os.environ["TOKENFLASH_BOOTSTRAP_PASSWORD"],
                    ),
                )
            ).raise_for_status()
            r = await c.post(
                "/v2/clusters",
                headers={"X-Organization-Id": str(producer)},
                json={"name": "g5-wire-test", "provider": "Docker"},
            )
            assert r.is_success, (r.status_code, r.text[:250])
            cluster_id = r.json()["id"]
            r = await c.post(
                "/v2/workers",
                json={
                    "name": "g5-wire-worker",
                    "hostname": "g5-wire-worker",
                    "ip": "127.0.0.1",
                    "ifname": "lo",
                    "port": 55688,
                    "status": None,
                    "cluster_id": cluster_id,
                    "worker_uuid": str(uuid4()),
                    "proxy_mode": "tunnel",
                },
            )
            assert r.is_success, (r.status_code, r.text[:250])
            worker_id = r.json()["id"]
            client_id = UUID(r.json()["worker_uuid"])
            token = r.json()["token"]
        async with async_session() as s:
            worker = await Worker.one_by_id(s, worker_id, refresh=True)
            principal_id = worker.system_principal_id
        handler = app.state.message_server_handler

        def start(uuid, bearer):
            client = MessageClient(
                url,
                uuid,
                cidrs=["127.0.0.1/32"],
                authenticator=BearerTokenAuthenticator(token=bearer),
            )
            pending.append(asyncio.create_task(client.run()))

        foreign_uuid = uuid4()
        start(foreign_uuid, token)
        start(client_id, token)
        current = await wait_registration(handler, client_id)
        assert await handler.local_client_connection(foreign_uuid) is None
        print(
            "STOCK_WORKER_REGISTER verified_real_token=yes uuid_mismatch_rejected=yes",
            flush=True,
        )

        async def exchange(target, body):
            target = replace(
                target,
                worker_id=worker_id,
                worker_principal_id=principal_id,
                cluster_id=cluster_id,
                worker_uuid=str(client_id),
                reverse_tunnel=True,
            )
            for failed in [
                replace(target, worker_principal_id=principal_id + 1),
                replace(target, reverse_tunnel=False),
            ]:
                try:
                    await BoundWorkspaceTunnel.bind(handler, failed)
                except ConnectionError:
                    pass
                else:
                    raise AssertionError("wrong identity or mode accepted")
            bound = await BoundWorkspaceTunnel.bind(handler, target)
            async with bound.open(handler) as tunnel:
                response, payload = await read_chat_reply(tunnel, body)
            assert not current.manager.connections(), current.manager.connections()
            start(client_id, token)
            newer = await wait_registration(
                handler, client_id, after=current.generation
            )
            assert newer.manager is not current.manager
            try:
                async with bound.open(handler):
                    raise AssertionError("old generation opened after reconnect")
            except ConnectionError:
                pass
            clean_headers = [
                (k, v)
                for k, v in response.headers
                if k not in (b"transfer-encoding", b"content-length")
            ]
            print(
                f"REAL_CPU_TUNNEL_HTTP status=200 generation={current.generation} "
                f"replaced_by={newer.generation} stale_refused=yes",
                flush=True,
            )
            return httpx.Response(
                response.status_code, headers=clean_headers, content=bytes(payload)
            )

        yield worker_id, principal_id, cluster_id, str(client_id), exchange
    finally:
        for task in pending:
            task.cancel()
        for task in pending:
            with suppress(asyncio.CancelledError):
                await task
        server.should_exit = True
        await asyncio.wait_for(serve, 15)


async def projection(worker):
    worker_id, principal_id, cluster_id, client_id, exchange = worker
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
                worker_id,
                principal_id,
                cluster_id,
                now(),
                now(),
                "127.0.0.1",
                port,
                client_id,
                True,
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
            raw = await exchange(target, body)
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
                pg_wal_restart=False,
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


async def main():
    facts = json.loads(Path("/state/facts.json").read_text())
    async with live_worker(facts["producer"]) as worker:
        await projection(worker)
        env = {**os.environ, "PAIR_API_PID": str(os.getpid())}
        proc = await asyncio.create_subprocess_exec(
            "/qa/venv/bin/python", "/fixed/probe.py", "audit", env=env
        )
        assert await asyncio.wait_for(proc.wait(), timeout=45) == 0


asyncio.run(main())
