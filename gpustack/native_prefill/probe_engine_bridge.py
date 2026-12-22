"""Two-container no-device proof. Real controllers, controlled native engine."""

import argparse
import asyncio
from dataclasses import replace
import os
from pathlib import Path
import signal
import socket
from types import SimpleNamespace as Obj
from uuid import uuid4

import aiohttp
from fastapi import FastAPI
import uvicorn

from gpustack.api import exceptions
from gpustack.native_prefill.engine_bridge import (
    EngineManagementServer,
    ManagedEngineOwner,
    register_worker_engine,
    unregister_worker_engine,
)
from gpustack.prefill_owner_runtime import (
    Binding,
    NativePin,
    NativePrefill,
    NativeReadback,
    OwnerRuntimeError,
    WorkerOwnedPrefillRuntime,
)
from gpustack.routes.worker import prefill_owner
from gpustack.server.managed_prefill_owner import ManagedPrefillOwner
from gpustack.server.prefill_cache_admission import (
    Deployment,
    Member,
    PrefillAdmissionAdapter,
)


BIND = Binding(
    1, 2, 3, 0, 9, 10, "probe-deployment", "probe-spec", "actual-socket-epoch", 2
)
P = Member(1, 2, "isolated-worker", 11, 3, 0, "prefill")
D = Member(2, 3, "decode-worker", 12, 4, 0, "decode")
R = Member(3, 4, "router-worker", 13, 5, 0, "router")
COHORT = Deployment(
    BIND.owner_principal_id,
    7,
    8,
    BIND.model_id,
    "fixture",
    BIND.group,
    BIND.spec,
    R,
    (P,),
    (D,),
)


class NativeFixture:
    async def hold(self, attempt, token_ids, maximum):
        print("ENGINE_NATIVE_HOLD", attempt, flush=True)
        if token_ids[0] == 9:
            await asyncio.Event().wait()  # Cancel this actual cross-container request.
        return NativePin("engine-assigned-" + attempt, 2)

    async def resume(self, attempt, native_id):
        print("ENGINE_NATIVE_RESUME", attempt, native_id, flush=True)
        return NativePrefill(
            tuple(
                NativeReadback(rank, attempt, native_id, BIND.epoch, 2, True, True)
                for rank in range(2)
            ),
            {"remote_request_id": native_id},
        )

    async def abort(self, attempt):
        print("ENGINE_NATIVE_RELEASE", attempt, flush=True)


async def engine(path):
    stopped = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stopped.set)
    service = EngineManagementServer(BIND, NativeFixture(), path, os.geteuid())
    await service.start()
    print("ENGINE_BRIDGE_READY", os.getpid(), flush=True)
    try:
        await stopped.wait()
    finally:
        await service.close()
    assert not Path(path).exists()
    print("ENGINE_BRIDGE_STOPPED_AND_SOCKET_REMOVED", flush=True)


async def worker(path):
    worker_runtime = WorkerOwnedPrefillRuntime()
    from gpustack.schemas.models import ModelInstancePublic

    instance = ModelInstancePublic.model_construct(
        id=BIND.instance_id,
        worker_id=BIND.worker_id,
        pid=BIND.pid,
        restart_count=BIND.restart,
        owner_principal_id=BIND.owner_principal_id,
        model_id=BIND.model_id,
        group_id=BIND.group,
        spec_digest=BIND.spec,
        role="prefill",
        pd_revision_id=7,
        draining_since=None,
        state="running",
    )

    def assigned(*, id):
        assert id == instance.id
        return Obj(plan=Obj(roles={"prefill": object()}))

    def current(*, id, use_cache):
        assert id == instance.id and use_cache is False
        return instance

    mgr = Obj(
        _worker_id=BIND.worker_id,
        prefill_owner_runtime=worker_runtime,
        _clientset=Obj(model_instances=Obj(get=current, get_pd_execution_config=assigned)),
    )
    try:
        await register_worker_engine(mgr, replace(BIND, restart=99), path, os.geteuid())
    except OwnerRuntimeError:
        pass
    else:
        raise AssertionError("stale launch cannot register")
    await register_worker_engine(mgr, BIND, path, os.geteuid())
    app = FastAPI()
    exceptions.register_handlers(app)
    app.state.serve_manager = mgr
    app.state.token = uuid4().hex
    app.state.config = Obj(token=uuid4().hex)
    app.include_router(prefill_owner.router)
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    api = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off"))
    api_task = asyncio.create_task(api.serve(sockets=[listener]))
    try:
        for _ in range(100):
            if api.started:
                break
            await asyncio.sleep(0.02)
        assert api.started
        async with aiohttp.ClientSession() as session:

            async def lookup(member):
                assert member == P
                return Obj(
                    id=member.worker_id,
                    token=app.state.token,
                    worker_uuid=member.worker_uuid,
                    system_principal_id=member.system_principal_id,
                    ip="127.0.0.1",
                    port=port,
                    owner_principal_id=BIND.owner_principal_id,
                    advertise_address=None,
                    get_proxy_address=lambda: None,
                    deleted_at=None,
                    unreachable=False,
                )

            async def decode(admission, result):
                assert (
                    result.retrieve.native_id
                    == result.transport_handle["remote_request_id"]
                )
                assert (
                    result.retrieve.attempt == admission.attempt
                    and result.retrieve.tokens == 2
                )
                return "fixture-existing-transport"

            async def fallback():
                raise AssertionError("matched native owner cannot fall back")

            provider = ManagedPrefillOwner(
                lookup, decode, proxy_client=session, no_proxy_client=session
            )
            adapter = PrefillAdmissionAdapter(provider, enabled=True)
            req = adapter.request(
                COHORT,
                {
                    "model": "fixture",
                    "temperature": 0,
                    "max_tokens": 4,
                    "prompt": [1, 2, 3],
                },
            )
            assert await adapter.send(req, fallback) == "fixture-existing-transport"
            print("REAL_WORKER_HTTP_TO_CROSS_CONTAINER_ENGINE", req.attempt, flush=True)

        # Exercise lost/aborted private call, and never report uncertain cleanup.
        client = ManagedEngineOwner(BIND, path, os.geteuid())
        attempt = uuid4().hex
        waiting = asyncio.create_task(client.hold(attempt, (9, 2, 3), 4))
        await asyncio.sleep(0.20)
        waiting.cancel()
        try:
            await waiting
        except asyncio.CancelledError:
            pass
        await client.abort(attempt)
        try:
            await client.hold(attempt, (1, 2, 3), 4)
        except (OwnerRuntimeError, OSError):
            pass
        else:
            raise AssertionError("released attempt must not survive a subsequent hold")
        await client.abort(attempt)
        print("CROSS_CONTAINER_CANCEL_FENCED_AND_ACKNOWLEDGED", attempt, flush=True)
    finally:
        api.should_exit = True
        await api_task
        listener.close()
        await unregister_worker_engine(mgr, BIND)
        await worker_runtime.close()
    print("WORKER_MANAGEMENT_STOPPED", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=["engine", "worker"])
    parser.add_argument("private_socket")
    args = parser.parse_args()
    asyncio.run((engine if args.role == "engine" else worker)(args.private_socket))


if __name__ == "__main__":
    main()
