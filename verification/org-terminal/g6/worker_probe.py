"""G6 single-hop verification against actual stock Worker proxy and CPU Qwen."""

import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
from uuid import uuid4

import aiohttp
from fastapi import FastAPI, Request
from fastapi.responses import Response
import httpx
import psutil
import uvicorn

from tokenflash.api import exceptions
from tokenflash.config.config import Config
from tokenflash.logging import setup_logging
from tokenflash.routes.worker.proxy import WorkerProxyRoutingMiddleware, router
from tokenflash.utils.model_instance_workers import ModelInstanceEndpoint
from tokenflash.worker.workspace_protected_proxy import (
    PreparedWorkerCall,
    WorkspaceProtectedProxy,
)
from tokenflash.worker.workspace_proxy_fence import (
    WorkspaceProxyFence,
    WorkspaceProxyTarget,
)


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def start_uvicorn(app, port):
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    task = asyncio.create_task(server.serve())
    for _ in range(100):
        if server.started:
            return server, task
        assert not task.done()
        await asyncio.sleep(0.03)
    raise AssertionError("HTTP server not ready")


async def wait_cpu(engine, cpu_port):
    async with httpx.AsyncClient(trust_env=False, timeout=2) as client:
        for _ in range(120):
            assert engine.returncode is None
            try:
                if (
                    await client.get(f"http://127.0.0.1:{cpu_port}/health")
                ).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.2)
    raise AssertionError("CPU engine not ready")


async def run_proof(endpoint_url, gate, worker_token, expected, launch, seen):
    body = json.dumps(
        dict(
            model="g6-cpu",
            messages=[dict(role="user", content="Say Hello.")],
            chat_template_kwargs={"enable_thinking": False},
            stream=False,
            max_tokens=8,
            temperature=0,
        ),
    ).encode()

    def prepared(current=launch):
        call = PreparedWorkerCall(
            expected,
            uuid4(),
            uuid4(),
            current,
            datetime.now(timezone.utc) + timedelta(seconds=60),
            sha256(body).digest(),
        )
        assert gate.remember(call)
        return call

    marker = "test-only-no-sensitive-value"
    call = prepared()

    def hdrs(attempt, token=worker_token):
        return {
            "Authorization": "Bearer " + token,
            "X-TokenFlash-Model-Instance": "model-3-7.static",
            "Content-Type": "application/json",
            "X-TokenFlash-Protected-Attempt": str(attempt.attempt_id),
            "X-API-KEY": marker,
            "Cookie": marker,
            "X-Request-ID": marker,
        }

    async with httpx.AsyncClient(
        base_url=endpoint_url, trust_env=False, timeout=20
    ) as c:
        path = "/v1/chat/completions"
        unauthorized = await c.post(path, headers=hdrs(call, marker), content=body)
        assert unauthorized.status_code == 401 and not seen
        response = await c.post(path, headers=hdrs(call), content=body)
        assert response.status_code == 200, (response.status_code, response.text[:150])
        assert response.headers["x-tokenflash-completed-attempt"] == str(
            call.attempt_id
        )
        assert response.json()["usage"]["completion_tokens"] > 0
        assert len(seen) == 1 and seen[0]["x-request-id"] == str(call.request_id)
        assert (
            not {
                "authorization",
                "x-api-key",
                "cookie",
                "x-tokenflash-protected-attempt",
            }
            & seen[0].keys()
        )
        replay = await c.post(path, headers=hdrs(call), content=body)
        assert replay.status_code == 503 and len(seen) == 1
        assert not gate.remember(call)
        stale = prepared(("stale-host-process", 0))
        refused = await c.post(path, headers=hdrs(stale), content=body)
        assert refused.status_code == 503 and len(seen) == 1
        print(
            "EXISTING_WORKER_PROXY_REAL_CPU_AUTHENTICATED",
            response.json()["usage"],
            flush=True,
        )
        print(
            "EXACT_BINDING_TEST internal_credential_containment=yes replay_refused=yes stale_launch_refused=yes response_attempt_matched=yes",
            flush=True,
        )


async def main():
    setup_logging()
    expected = WorkspaceProxyTarget(3, 7, 11, 1)
    seen = []
    proc = None
    servers = []
    cpu_port, recorder_port, worker_port = free_port(), free_port(), free_port()
    worker_token = "g6-local-fixture-" + uuid4().hex
    try:
        with Path("/state/llama.log").open("wb") as fd:
            proc = await asyncio.create_subprocess_exec(
                "/engine/llama-server",
                "-m",
                "/model.gguf",
                "--host",
                "127.0.0.1",
                "--port",
                str(cpu_port),
                "--alias",
                "g6-cpu",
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
                stdout=fd,
                stderr=fd,
                env={
                    **os.environ,
                    "LD_LIBRARY_PATH": "/engine",
                    "OMP_NUM_THREADS": "2",
                },
            )
        await wait_cpu(proc, cpu_port)

        async def observe(target):
            if target != expected:
                return None
            with suppress(psutil.NoSuchProcess):
                process = psutil.Process(proc.pid)
                if any(
                    conn.status == "LISTEN" and conn.laddr.port == cpu_port
                    for conn in process.net_connections(kind="tcp")
                ):
                    return process.pid, process.create_time()
            return None

        launch = await observe(expected)
        assert launch is not None
        gate = WorkspaceProtectedProxy(
            fence=WorkspaceProxyFence(expected, enabled=True), observe=observe
        )
        recorder = FastAPI()

        @recorder.post("/v1/chat/completions")
        async def observe_actual_headers(request: Request):
            seen.append(dict(request.headers))
            async with httpx.AsyncClient(trust_env=False, timeout=15) as client:
                r = await client.post(
                    f"http://127.0.0.1:{cpu_port}/v1/chat/completions",
                    content=await request.body(),
                    headers={"Content-Type": "application/json"},
                )
            return Response(
                r.content, status_code=r.status_code, media_type="application/json"
            )

        servers.append(await start_uvicorn(recorder, recorder_port))
        worker = FastAPI()
        worker.state.token = worker_token
        worker.state.config = Config(data_dir="/state")
        worker.state.worker_ip_getter = lambda: "127.0.0.1"
        worker.state.get_instance_endpoint_by_model_instance_id = lambda iid, **kw: (
            ModelInstanceEndpoint(3, 7, 11, recorder_port, restart_count=1)
            if iid == 7 and kw.get("model_id") == 3
            else None
        )
        worker.state.workspace_protected_proxy = gate
        worker.add_middleware(WorkerProxyRoutingMiddleware)
        worker.include_router(router)
        exceptions.register_handlers(worker)
        async with aiohttp.ClientSession(trust_env=False) as client:
            worker.state.http_client_no_proxy = client
            servers.append(await start_uvicorn(worker, worker_port))
            await run_proof(
                f"http://127.0.0.1:{worker_port}",
                gate,
                worker_token,
                expected,
                launch,
                seen,
            )
    finally:
        for server, task in reversed(servers):
            server.should_exit = True
            await asyncio.wait_for(task, 15)
        if proc and proc.returncode is None:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), 10)


if __name__ == "__main__":
    asyncio.run(main())
