"""Native provider route tests use only a disposable local database and a mock transport."""

import json
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient, MockTransport
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.api import exceptions, middlewares
from tokenflash.routes import openai, provider_chat
from tokenflash.schemas.model_provider import (
    DeepseekConfig,
    ModelProvider,
    ProviderModel,
)
from tokenflash.schemas.model_routes import (
    AccessPolicyEnum,
    ModelRoute,
    ModelRouteTarget,
    TargetStateEnum,
)
from tokenflash.schemas.principals import PrincipalType, platform_principal_id
from tokenflash.server.cache import cache
from tokenflash.server.services import ModelRouteService

ALIAS = "service-flash"
UPSTREAM = "deepseek-flash"
OWNER = platform_principal_id()
ROUTE = 101


def chat_result():
    return {
        "id": "chatcmpl-unit",
        "model": UPSTREAM,
        "object": "chat.completion",
        "created": 1775511800,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "OK"},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 19,
            "completion_tokens": 2,
            "total_tokens": 21,
            "prompt_cache_hit_tokens": 8,
        },
    }


def stream_body():
    base = chat_result()
    base["object"] = "chat.completion.chunk"
    usage = base.pop("usage")
    base["choices"] = [
        {
            "index": 0,
            "delta": {"role": "assistant", "content": "OK ✓"},
            "finish_reason": None,
        }
    ]
    first = json.dumps(base, ensure_ascii=False)
    base.update(choices=[], usage=usage)
    final = json.dumps(base)
    return (
        f": keepalive\r\n\r\ndata:{first}\r\n\r\ndata: {final}\n\ndata: {final}\n\ndata: [DONE]\n\n"
    ).encode()


class Pieces(httpx.AsyncByteStream):
    async def __aiter__(self):
        for b in stream_body():
            yield bytes([b])


@pytest_asyncio.fixture
async def backend(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    await cache.clear()
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as db:
            route = ModelRoute(
                id=ROUTE,
                name=ALIAS,
                ready_targets=1,
                targets=1,
                owner_principal_id=OWNER,
            )
            provider = ModelProvider(
                id=21,
                name="Unit provider",
                config=DeepseekConfig(type="deepseek"),
                owner_principal_id=OWNER,
                api_tokens=["test-credential"],
                models=[ProviderModel(name=UPSTREAM, category="llm")],
            )
            target = ModelRouteTarget(
                id=79,
                name="target",
                route_name=ALIAS,
                route_id=ROUTE,
                provider_id=provider.id,
                overridden_model_name=UPSTREAM,
                weight=100,
                state=TargetStateEnum.ACTIVE,
            )
            db.add_all([route, provider, target])
            await db.commit()
            await db.refresh(provider)

            @asynccontextmanager
            async def session():
                yield db

            user = SimpleNamespace(id=31, is_admin=True, kind=PrincipalType.USER)
            release = Mock()
            setup = SimpleNamespace(
                calls=[],
                session=db,
                route=route,
                provider=provider,
                target=target,
                user=user,
                release=release,
                acquire=AsyncMock(return_value=release),
                metered=[],
                auth=AsyncMock(return_value=True),
                context=SimpleNamespace(
                    current_principal_id=None, is_platform_admin=True
                ),
                respond=lambda request: httpx.Response(200, json=chat_result()),
            )

            def handler(request):
                setup.calls.append(request)
                return setup.respond(request)

            def mock_client(**kwargs):
                assert kwargs.pop("proxy") is None
                assert kwargs["follow_redirects"] is False
                return AsyncClient(transport=MockTransport(handler), **kwargs)

            async def save(metrics):
                setup.metered.extend(metrics)

            monkeypatch.setattr(openai, "async_session", session)
            monkeypatch.setattr(
                openai.UserService, "model_allowed_for_user", setup.auth
            )
            monkeypatch.setattr(openai, "_acquire_inference_limits", setup.acquire)
            monkeypatch.setattr(openai, "check_proxy_ip", Mock())
            monkeypatch.setattr(
                provider_chat,
                "resolve_tenant_context",
                AsyncMock(return_value=setup.context),
            )
            monkeypatch.setattr(provider_chat.httpx, "AsyncClient", mock_client)
            monkeypatch.setattr(middlewares, "accumulate_gateway_metrics", save)
            app = FastAPI()
            exceptions.register_handlers(app)
            app.add_middleware(middlewares.ModelUsageMiddleware)

            @app.post("/v1/chat/completions")
            async def complete(request: Request):
                request.state.user = user
                request.state.start_time = datetime.now().astimezone()
                request.state.inference_access = {}
                body = await request.json()
                return await openai._proxy_standard_request(
                    request,
                    user,
                    "chat/completions",
                    body["model"],
                    body.get("stream", False),
                    body,
                    None,
                )

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:

                async def send(stream=False):
                    return await client.post(
                        "/v1/chat/completions",
                        json={
                            "model": ALIAS,
                            "messages": [{"role": "user", "content": "OK"}],
                            "stream": stream,
                            "max_tokens": 64,
                        },
                        headers={
                            "authorization": "Bearer caller",
                            "cookie": "unused=session",
                            "x-organization-id": "31",
                            "x-internal": "private",
                        },
                    )

                setup.send = send
                yield setup
    finally:
        await engine.dispose()
        await cache.clear()


@pytest.mark.asyncio
async def test_provider_metadata_shows_display_name_only(backend):
    service = ModelRouteService(backend.session)
    (target,) = await service.resolve_route_targets(ALIAS)
    assert (
        target.provider_id == 21 and target.target_id == 79 and target.model_id is None
    )
    assert target.overridden_model_name == UPSTREAM
    labels = await provider_chat.external_route_labels(backend.session, [backend.route])
    assert labels == {ROUTE: ("Unit provider",)}
    row = openai._route_to_oai_model(backend.route, {}, True, False, labels[ROUTE])
    assert row.meta == {
        "external_provider": True,
        "external_provider_names": ["Unit provider"],
    }
    assert row.id == ALIAS and UPSTREAM not in repr(row)
    assert (
        openai._route_to_oai_model(backend.route, {}, False, False, labels[ROUTE]).meta
        is None
    )
    assert "credential" not in repr(row)


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_provider_chat_with_usage_and_credentials(backend, stream):
    if stream:
        backend.respond = lambda req: httpx.Response(
            200,
            stream=Pieces(),
            headers={"content-type": "text/event-stream; charset=utf-8"},
        )
    response = await backend.send(stream)
    assert response.status_code == 200, response.text
    assert "OK" in response.text and "credential" not in response.text
    if stream:
        assert response.text.endswith("data: [DONE]\n\n") and "✓" in response.text
    (req,) = backend.calls
    assert str(req.url) == "https://api.deepseek.com/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer test-credential"
    assert all(
        key not in req.headers for key in ("cookie", "x-internal", "x-organization-id")
    )
    data = json.loads(req.content)
    assert data["model"] == UPSTREAM and data["max_tokens"] == 64
    if stream:
        assert data["stream_options"] == {"include_usage": True}
    backend.acquire.assert_awaited_once()
    backend.release.assert_called_once()
    openai.check_proxy_ip.assert_called_once()
    (usage,) = backend.metered
    assert usage.completed and usage.status_code == 200
    assert usage.model_id is None and usage.model == UPSTREAM
    assert usage.provider_id == 21 and usage.model_route_id == ROUTE
    assert (usage.input_token, usage.input_cached_token, usage.output_token) == (
        19,
        8,
        2,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason",
    [
        "ungranted",
        "changed",
        "foreign",
        "deleted",
        "disabled",
        "removed",
        "empty",
        "header",
    ],
)
async def test_invalid_target_never_sends(backend, reason):
    if reason == "ungranted":
        backend.auth.return_value = False
    elif reason == "header":
        backend.context.current_principal_id = 999
        backend.route.access_policy = AccessPolicyEnum.ALLOWED_PRINCIPALS
    elif reason == "foreign":
        other = ModelProvider(
            id=22,
            name="Other",
            owner_principal_id=999,
            config=backend.provider.config,
            models=backend.provider.models,
            api_tokens=["other-credential"],
        )
        backend.session.add(other)
        backend.target.provider_id = other.id
    elif reason == "deleted":
        backend.provider.deleted_at = datetime.now()
    elif reason == "disabled":
        backend.target.state = TargetStateEnum.UNAVAILABLE
    elif reason == "removed":
        backend.provider.models = []
    elif reason == "empty":
        backend.provider.api_tokens = []
    elif reason == "changed":
        assert await ModelRouteService(backend.session).resolve_route_targets(ALIAS)
        backend.target.overridden_model_name = "unbound"
    await backend.session.commit()
    if reason in ("foreign", "deleted", "disabled"):
        assert await provider_chat.external_route_labels(
            backend.session, [backend.route]
        ) == {ROUTE: ()}
    response = await backend.send()
    assert response.status_code in (403, 404, 503)
    assert not backend.calls and not backend.metered
    backend.acquire.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code,expected", [(401, 502), (302, 502), (402, 402), (429, 429), (503, 503)]
)
@pytest.mark.parametrize("stream", [False, True])
async def test_upstream_error_not_charged_or_disclosed(backend, code, expected, stream):
    backend.respond = lambda req: httpx.Response(
        code,
        headers={"location": "https://example.org/", "set-cookie": "x=secret"},
        json={"error": {"message": "test-credential"}},
    )
    response = await backend.send(stream)
    assert response.status_code == expected and response.json()["error"]["code"] == code
    assert "test-credential" not in response.text
    assert "set-cookie" not in response.headers and "location" not in response.headers
    assert len(backend.calls) == 1
    backend.release.assert_called_once()
    (usage,) = backend.metered
    assert (
        not usage.completed
        and usage.status_code == expected
        and usage.provider_id == 21
    )


@pytest.mark.asyncio
async def test_interrupted_stream_cannot_bill_partial_usage(backend):
    backend.respond = lambda req: httpx.Response(
        200,
        content=stream_body().split(b"data: [DONE]")[0],
        headers={"content-type": "text/event-stream"},
    )
    response = await backend.send(True)
    assert "provider_error" in response.text
    (usage,) = backend.metered
    assert not usage.completed and usage.status_code == 502
    backend.release.assert_called_once()
