"""Authenticated Worker proxy contract with an actual CPU HTTP test upstream."""

from contextlib import asynccontextmanager
from secrets import token_hex
from types import SimpleNamespace

from aiohttp import ClientSession, web
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest

from gpustack.api.exceptions import register_handlers
from gpustack.gateway.utils import router_header_key
from gpustack.routes.worker import proxy as mod
from gpustack.utils.model_instance_workers import ModelInstanceEndpoint


@asynccontextmanager
async def _fixture():
    upstream_headers = []
    requests = []
    app = web.Application()

    async def upstream(incoming):
        upstream_headers.append(incoming.headers)
        return web.json_response({"answer": "private-no-device-http"})

    app.router.add_post("/v1/completions", upstream)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    live, enrollment = token_hex(20), token_hex(20)
    endpoint = ModelInstanceEndpoint(11, 22, 33, port, restart_count=4, dp_rank=0)
    role = SimpleNamespace(available=True)

    def resolve(candidate):
        requests.append(candidate)
        if not role.available:
            raise ValueError("no Worker-owned role")
        return "127.0.0.1", port

    worker = FastAPI()
    register_handlers(worker)
    worker.add_middleware(mod.WorkerProxyRoutingMiddleware)
    worker.include_router(mod.router)
    worker.state.token = live
    worker.state.config = SimpleNamespace(token=enrollment)
    worker.state.get_instance_endpoint_by_model_instance_id = lambda *_a, **_kw: endpoint
    worker.state.serve_manager = SimpleNamespace(
        _operator_managed_factory=object(), resolve_protected_inference_endpoint=resolve,
    )

    def no_fallback():
        raise AssertionError("protected request fell back to Worker host")
    worker.state.worker_ip_getter = no_fallback
    async with ClientSession(trust_env=False) as direct:
        worker.state.http_client_no_proxy = direct
        worker.state.http_client = None
        transport = ASGITransport(app=worker)
        async with AsyncClient(transport=transport, base_url="http://worker.fixture") as client:
            try:
                yield client, endpoint, live, enrollment, upstream_headers, requests, role
            finally:
                await runner.cleanup()


@pytest.mark.asyncio
async def test_private_proxy_requires_live_worker_credential_and_keeps_headers_private():
    async with _fixture() as (client, endpoint, live, enroll, calls, resolution, _):
        headers = {router_header_key: "model-11-22-dp0.static"}
        assert (await client.post("/v1/completions", headers=headers)).status_code == 401
        assert not calls and not resolution
        res = await client.post("/v1/completions", headers={**headers, "authorization": f"Bearer {enroll}"})
        assert res.status_code == 403
        assert not calls
        res = await client.post("/v1/completions", headers={
            **headers, "authorization": f"Bearer {live}", "x-api-key": "not-for-engine",
            "proxy-authorization": "not-for-engine", "cookie": "session=not-for-engine",
        }, json={"prompt": "regular request"})
        assert res.status_code == 200 and res.json() == {"answer":"private-no-device-http"}
        assert resolution[-1] is endpoint and len(calls) == 1
        forbidden = {"authorization", "x-api-key", "proxy-authorization", "cookie", router_header_key.lower()}
        assert not forbidden.intersection({key.lower() for key in calls[0]})


@pytest.mark.asyncio
async def test_protected_unavailable_never_falls_back_to_worker_host():
    async with _fixture() as (client, _, live, _, calls, _resolution, role):
        headers = {router_header_key: "model-11-22-dp0.static", "authorization": f"Bearer {live}"}
        role.available = False
        response = await client.post("/v1/completions", headers=headers)
        assert response.status_code == 503
        assert "no Worker-owned role" not in response.text
        assert not calls
        role.available = True
        assert (await client.post("/learn-something-else", headers=headers)).status_code == 404
        assert not calls
