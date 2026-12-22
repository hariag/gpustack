import asyncio
import socket
from contextlib import asynccontextmanager
from types import SimpleNamespace as Obj

import aiohttp
import pytest
import uvicorn
from fastapi import FastAPI

from gpustack.api import exceptions
from gpustack.routes.worker import prefill_owner
from gpustack.server.managed_prefill_owner import ManagedPrefillOwner
from gpustack.server.prefill_cache_admission import (
    CacheRetrieveUnconfirmed,
    Deployment,
    Member,
    PrefillAdmissionAdapter,
)


P = Member(2, 2, "worker-2", 22, 101, 0, "prefill")
D = Member(3, 3, "worker-3", 33, 102, 0, "decode")
R = Member(1, 1, "worker-1", 11, 100, 0, "router")
COHORT = Deployment(15, 16, 17, 18, "model", "group", "spec", R, (P,), (D,))
BODY = dict(model="scope/model", temperature=0, prompt=[1, 2, 3], max_tokens=2)


class EngineFixture:
    def __init__(self, mode):
        self.mode = mode
        self.trace = []

    async def reserve(self, instance_id, c):
        self.trace.append(("reserve", c.attempt, c.token_ids))
        return self.identifiers(c) | {"tokens": 2}

    async def status(self, instance_id, c):
        self.trace.append(("status", c.attempt, c.lease))
        return self.identifiers(c) | {"active": True}

    async def resume(self, instance_id, c):
        self.trace.append(("resume", c.attempt, c.lease))
        values = self.identifiers(c)
        if self.mode == "wrong":
            values = values | {"native_id": "foreign"}
        return values | {"tokens": 2, "transport_handle": "existing-managed-transport"}

    async def release(self, instance_id, c):
        self.trace.append(("release", c.attempt, c.lease))
        return {"released": True}

    def identifiers(self, c):
        return dict(
            version=1,
            attempt=c.attempt,
            owner_epoch="owner-generation",
            native_id="native-request",
            reservation="one-held-request",
        )


@asynccontextmanager
async def lifecycle(mode, runtime=None):
    engine = EngineFixture(mode)
    records = []
    from gpustack.schemas.models import ModelInstancePublic

    instance = ModelInstancePublic.model_construct(
        id=P.instance_id,
        worker_id=P.worker_id,
        pid=P.pid,
        restart_count=P.restart,
        owner_principal_id=COHORT.principal_id,
        model_id=COHORT.model_id,
        group_id=COHORT.group_id,
        spec_digest=COHORT.spec_digest,
        role="prefill",
        pd_revision_id=7,
        draining_since=None,
        state="running",
    )

    def assigned(*, id):
        assert id == instance.id
        if mode == "server-rejected":
            raise ValueError("fixture models server conflict")
        return Obj(plan=Obj(roles={"prefill": object()}))

    def current(*, id, use_cache):
        records.append((id, use_cache))
        return instance

    manager = Obj(
        _worker_id=P.worker_id,
        _clientset=Obj(model_instances=Obj(get=current, get_pd_execution_config=assigned)),
        prefill_owner_runtime=runtime
        if runtime is not None
        else (engine if mode != "disabled" else None),
    )
    app = FastAPI()
    exceptions.register_handlers(app)
    app.state.token = "trusted-worker-token"
    app.state.config = Obj(token="bootstrap-token")
    app.state.serve_manager = manager
    app.include_router(prefill_owner.router)
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, access_log=False, log_level="warning", lifespan="off")
    )
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(0.01)
        assert server.started
        async with aiohttp.ClientSession() as session:
            worker = Obj(
                id=P.worker_id,
                token=app.state.token,
                worker_uuid=P.worker_uuid,
                system_principal_id=P.system_principal_id,
                ip="127.0.0.1",
                owner_principal_id=COHORT.principal_id,
                port=port,
                advertise_address=None,
                get_proxy_address=lambda: None,
                deleted_at=None,
                unreachable=False,
            )
            yield engine, instance, worker, session, records
    finally:
        server.should_exit = True
        await task
        listener.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["success", "wrong", "disabled", "stale", "server-rejected"])
async def test_standard_worker_bearer_http_lifecycle(mode):
    async with lifecycle(mode) as (engine, instance, worker, session, records):
        served = []

        async def decode(a, stage):
            served.append((a.attempt, stage.retrieve.native_id, stage.transport_handle))
            return "existing-decode-response"

        async def fallback():
            return "standard-fallback"

        async def read_worker(member):
            assert member == P
            return worker

        provider = ManagedPrefillOwner(
            read_worker, decode, proxy_client=session, no_proxy_client=session
        )
        adapter = PrefillAdmissionAdapter(provider, enabled=True)
        request = adapter.request(COHORT, BODY)
        if mode == "stale":
            instance.restart_count = 1
        if mode == "wrong":
            with pytest.raises(CacheRetrieveUnconfirmed):
                await adapter.send(request, fallback)
            assert not served
            assert [row[0] for row in engine.trace] == [
                "reserve",
                "status",
                "resume",
                "release",
            ]
        elif mode in ("disabled", "stale", "server-rejected"):
            assert await adapter.send(request, fallback) == "standard-fallback"
            assert not engine.trace and not served
        else:
            assert await adapter.send(request, fallback) == "existing-decode-response"
            assert served == [
                (request.attempt, "native-request", "existing-managed-transport")
            ]
            assert [row[0] for row in engine.trace] == [
                "reserve",
                "status",
                "resume",
                "status",
                "release",
            ]
            assert records == [(P.instance_id, False)] * 4
        assert all(row[1] == request.attempt for row in engine.trace)


@pytest.mark.asyncio
async def test_worker_rejects_generic_registration_bearer_and_foreign_scope():
    async with lifecycle("success") as (engine, instance, worker, session, records):
        command = dict(
            attempt="f" * 32,
            owner_principal_id=COHORT.principal_id,
            worker_id=P.worker_id,
            model_id=COHORT.model_id,
            group=COHORT.group_id,
            spec=COHORT.spec_digest,
            pid=P.pid,
            restart=P.restart,
            token_ids=[1, 2, 3],
            max_tokens=2,
        )
        endpoint = f"http://127.0.0.1:{worker.port}{prefill_owner.PREFIX}/{P.instance_id}/reserve"
        for token in ("bootstrap-token", "user-token"):
            async with session.post(
                endpoint, json=command, headers={"Authorization": f"Bearer {token}"}
            ) as r:
                assert r.status == 401
        async with session.post(
            endpoint,
            json=command | {"owner_principal_id": 99},
            headers={"Authorization": "Bearer trusted-worker-token"},
        ) as r:
            assert r.status == 409
        assert not engine.trace


@pytest.mark.asyncio
async def test_default_lookup_refreshes_exact_db_registered_worker(monkeypatch):
    from gpustack.schemas.workers import Worker
    from gpustack.server import db
    from gpustack.server.managed_prefill_owner import lookup_registered_worker

    reads = []
    current_worker = Obj(id=P.worker_id, worker_uuid=P.worker_uuid)
    session = Obj(expunge=lambda worker: reads.append(("detach", worker)))

    @asynccontextmanager
    async def new_session():
        yield session

    async def by_id(actual_session, worker_id, *, refresh):
        assert actual_session is session
        reads.append(("read", worker_id, refresh))
        return current_worker

    monkeypatch.setattr(db, "async_session", new_session)
    monkeypatch.setattr(Worker, "one_by_id", by_id)
    assert await lookup_registered_worker(P) is current_worker
    assert reads == [("read", P.worker_id, True), ("detach", current_worker)]


@pytest.mark.asyncio
async def test_real_managed_http_calls_worker_owned_native_runtime():
    from gpustack.prefill_owner_runtime import (
        Binding,
        NativePin,
        NativePrefill,
        NativeReadback,
        WorkerOwnedPrefillRuntime,
        observe_device_future,
    )

    binding = Binding(
        P.instance_id,
        P.worker_id,
        P.pid,
        P.restart,
        COHORT.principal_id,
        COHORT.model_id,
        COHORT.group_id,
        COHORT.spec_digest,
        "real-epoch-fixture",
        2,
    )
    calls = []

    class DeviceFixture:
        event_ = object()

        def result(self):
            return True

    class Native:
        async def hold(self, attempt, tokens, limit):
            calls.append(("native-hold", attempt, tokens))
            return NativePin("native-not-http-id", 2)

        async def resume(self, attempt, native_id):
            calls.append(("native-resume", attempt, native_id))
            reads = []
            for rank in range(2):
                future = observe_device_future(
                    DeviceFixture(),
                    DeviceFixture,
                    attempt=attempt,
                    binding=binding,
                    native_id=native_id,
                    rank=rank,
                    tokens=2,
                    record=reads.append,
                )
                future.result()
            assert all(isinstance(item, NativeReadback) for item in reads)
            return NativePrefill(tuple(reads), "opaque-native-pd")

        async def abort(self, attempt):
            calls.append(("native-release", attempt))

    runtime = WorkerOwnedPrefillRuntime()
    await runtime.register(binding, Native())
    try:
        async with lifecycle("success", runtime) as (_, _, worker, session, records):

            async def decode(a, stage):
                calls.append(
                    (
                        "decode",
                        a.attempt,
                        stage.retrieve.native_id,
                        stage.retrieve.tokens,
                    )
                )
                return "normal-decode"

            async def fallback():
                raise AssertionError("valid native owner must not use fallback")

            async def locate(_):
                return worker

            provider = ManagedPrefillOwner(
                locate, decode, proxy_client=session, no_proxy_client=session
            )
            adapter = PrefillAdmissionAdapter(provider, enabled=True)
            request = adapter.request(COHORT, BODY)
            assert await adapter.send(request, fallback) == "normal-decode"
            assert calls == [
                ("native-hold", request.attempt, (1, 2, 3)),
                ("native-resume", request.attempt, "native-not-http-id"),
                ("decode", request.attempt, "native-not-http-id", 2),
                ("native-release", request.attempt),
            ]
            assert records == [(P.instance_id, False)] * 4
    finally:
        await runtime.close()
