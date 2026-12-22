"""Review-only control-flow checks, not a real Worker/PG acceptance."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from gpustack.api import exceptions
from gpustack.api.workspace_route_identity import NativeWorkspaceReviewPolicy
from gpustack.api.workspace_worker_binding import DedicatedPilotPolicy
from gpustack.routes import workspace_protected_ingress as ingress
from gpustack.schemas.config import GatewayModeEnum
from gpustack.server.deps import get_current_user
from gpustack.server.workspace_native_execution import NativeWorkspaceExecution

VALID = {
    "model": "synthetic/approved",
    "messages": [{"role": "user", "content": "hello"}],
    "stream": False,
    "max_tokens": 8,
}


@pytest.fixture
def app_and_cell():
    app = FastAPI()
    exceptions.register_handlers(app)
    app.state.server_config = SimpleNamespace(
        gateway_mode=GatewayModeEnum.disabled, enable_cors=False
    )
    actor = SimpleNamespace(id=7)

    async def login_only_for_unit_test(request: Request):
        request.state.user = actor
        return actor

    app.dependency_overrides[get_current_user] = login_only_for_unit_test
    inactive = NativeWorkspaceExecution(policy=DedicatedPilotPolicy(), worker=None)
    cell = ingress.ProtectedIngressCell(
        VALID["model"], NativeWorkspaceReviewPolicy(True, frozenset({8})), inactive
    )
    return app, cell


@pytest.mark.parametrize(
    "method,path", [("GET", "/models"), ("POST", "/chat/completions")]
)
def test_default_unmounted(app_and_cell, method, path):
    app, _ = app_and_cell
    with TestClient(app) as client:
        assert client.request(method, ingress.PREFIX + path).status_code == 404


@pytest.mark.parametrize("supplier_state", ["removed", "unverified-executor", "cors"])
def test_mounted_without_live_authority_does_not_offer_catalog_or_execute(
    app_and_cell, supplier_state
):
    app, cell = app_and_cell
    if supplier_state == "cors":
        app.state.server_config.enable_cors = True
    ingress.mount_protected_workspace_ingress(
        app,
        cell=lambda: None if supplier_state == "removed" else cell,
        reserved=cell,
    )
    with TestClient(app) as client:
        assert client.get(ingress.PREFIX + "/models").status_code == 503
        response = client.post(ingress.PREFIX + "/chat/completions", json=VALID)
        assert response.status_code == 503


def test_withdrawn_policy_keeps_original_ordinary_name_reserved(app_and_cell):
    app, cell = app_and_cell
    ingress.mount_protected_workspace_ingress(app, cell=lambda: None, reserved=cell)

    @app.get("/unit-fence")
    async def check(request: Request):
        await ingress.deny_reserved_workspace_route(request, VALID["model"])

    with TestClient(app) as client:
        assert client.get("/unit-fence").status_code == 404


@pytest.mark.parametrize(
    "changes,code",
    [
        ({}, 200),
        ({"model": "synthetic/ordinary"}, 404),
        ({"stream": True}, 400),
        ({"stream": "false"}, 400),
        ({"max_tokens": True}, 400),
        ({"max_tokens": 129}, 400),
        ({"other": "unknown"}, 400),
        ({"messages": [{"role": "system", "content": "other"}]}, 400),
        ({"messages": [{"role": "user", "content": "\ud800"}]}, 400),
    ],
)
def test_narrow_json_body_without_dispatch(app_and_cell, changes, code):
    app, _ = app_and_cell

    @app.post("/unit-body")
    async def check(request: Request):
        return await ingress._chat_body(request, VALID["model"])

    with TestClient(app) as client:
        import json

        response = client.post(
            "/unit-body",
            content=json.dumps(VALID | changes),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == code


@pytest.mark.parametrize(
    "actor_headers",
    [
        [],
        [("x-gpustack-workspace-actor", "8")],
        [("x-gpustack-workspace-actor", "07")],
        [("x-gpustack-workspace-actor", "7"), ("x-gpustack-workspace-actor", "7")],
    ],
)
def test_actor_mismatch_stops_before_org_resolution(app_and_cell, actor_headers):
    import asyncio

    from gpustack.api.exceptions import ForbiddenException

    app, _ = app_and_cell
    actor = SimpleNamespace(id=7)
    request = Request(
        {
            "type": "http",
            "app": app,
            "headers": [(b"x-gpustack-workspace-contract", b"native-review-2")]
            + [(k.encode(), v.encode()) for k, v in actor_headers],
        }
    )
    request.state.user = actor

    class NoQueries:
        def __getattr__(self, name):
            raise AssertionError("Unexpected access before actor match")

    with pytest.raises(ForbiddenException):
        asyncio.run(ingress._actor(request, actor, NoQueries()))
