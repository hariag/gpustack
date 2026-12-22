"""Exercise the real native OpenAI handler with an injected worker-side adapter."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from starlette.datastructures import State

from gpustack.api.exceptions import NotFoundException
from gpustack.routes import openai as openai_route
from gpustack.server.services import RouteTargetResolution
from tests.utils.mock import mock_async_session


def _request():
    req = MagicMock()
    req.state = State()
    req.method = "POST"
    req.headers = {"content-type": "application/json"}
    req.receive = AsyncMock(side_effect=asyncio.Event().wait)
    return req


@pytest.mark.asyncio
async def test_prefill_owner_adapter_uses_existing_post_authorization_route(
    monkeypatch,
):
    from gpustack.server.prefill_cache_admission import PrefillAdmissionAdapter

    req = _request()
    req.url.path = "/v1/completions"
    req.json = AsyncMock(
        return_value={
            "model": "qwen3",
            "prompt": [1, 2, 3],
            "temperature": 0,
            "max_tokens": 2,
        }
    )
    user = SimpleNamespace(id=99)

    def row(i, role):
        return SimpleNamespace(
            id=i,
            name=f"qwen3-{role}",
            model_id=1,
            model_name="qwen3",
            worker_id=i,
            port=9000,
            cluster_id=5,
            owner_principal_id=12,
            pid=100 + i,
            restart_count=1,
            role=role,
            group_id="current",
            spec_digest="v1",
            deleted_at=None,
            draining_since=None,
            state="running",
        )

    def worker(i):
        return SimpleNamespace(
            id=i,
            cluster_id=5,
            owner_principal_id=12,
            worker_uuid=f"worker-{i}",
            system_principal_id=1000 + i,
            state="ready",
            deleted_at=None,
            unreachable=False,
            ip="127.0.0.1",
        )

    instances = [row(1, "router"), row(2, "prefill"), row(3, "decode")]
    model = SimpleNamespace(id=1, name="qwen3", owner_principal_id=12)
    route = SimpleNamespace(id=3, owner_principal_id=12)
    org = SimpleNamespace(user=user, current_principal_id=12, org_role="member")
    monkeypatch.setattr(openai_route, "async_session", lambda: mock_async_session())
    monkeypatch.setattr(
        openai_route.UserService, "model_allowed_for_user", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(openai_route, "mutate_request", MagicMock())
    monkeypatch.setattr(
        openai_route.ModelRouteService,
        "resolve_route_targets",
        AsyncMock(
            return_value=[
                RouteTargetResolution(model_id=1, overridden_model_name=None, weight=1)
            ]
        ),
    )
    monkeypatch.setattr(
        openai_route, "get_running_instance", AsyncMock(return_value=instances[0])
    )
    monkeypatch.setattr(
        openai_route,
        "_select_managed_endpoint",
        AsyncMock(return_value=(instances[0], None)),
    )
    monkeypatch.setattr(
        openai_route, "_get_dispatch_worker", AsyncMock(return_value=worker(1))
    )
    monkeypatch.setattr(
        openai_route.Worker,
        "one_by_id",
        AsyncMock(side_effect=lambda _s, i, **_kw: worker(i)),
    )
    monkeypatch.setattr(
        openai_route.ModelService, "get_by_id", AsyncMock(return_value=model)
    )
    monkeypatch.setattr(
        openai_route.ModelRouteService, "get_by_name", AsyncMock(return_value=route)
    )
    monkeypatch.setattr(
        openai_route.ModelInstanceService,
        "get_running_instances",
        AsyncMock(return_value=instances),
    )
    monkeypatch.setattr(
        openai_route, "resolve_tenant_context", AsyncMock(return_value=org)
    )

    observed = []

    async def send(_self, admitted, _fallback):
        observed.append(admitted)
        return SimpleNamespace(status=200, headers={}), b'{"choices":[]}'

    monkeypatch.setattr(PrefillAdmissionAdapter, "send", send)
    req.app.state.prefill_admission = PrefillAdmissionAdapter(object(), enabled=True)
    response = await openai_route.proxy_request_by_model(req, user)
    assert response.status_code == 200
    assert len(observed) == 1
    admitted = observed[0]
    assert admitted.deployment.principal_id == 12
    assert admitted.deployment.model_id == 1
    assert admitted.deployment.prefill[0].worker_id == 2
    assert admitted.token_ids == (1, 2, 3)

    # Reject model access before touching the cache provider, even if it was installed.
    openai_route.UserService.model_allowed_for_user.return_value = False
    with pytest.raises(NotFoundException):
        await openai_route.proxy_request_by_model(req, user)
    assert len(observed) == 1
