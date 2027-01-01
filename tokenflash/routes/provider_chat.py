"""Native Chat Completions dispatch for declared provider-backed route targets."""

import json
import random
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx
from sqlalchemy import and_
from sqlmodel import select

from tokenflash.api.exceptions import NotFoundException, ServiceUnavailableException
from tokenflash.api.tenant import resolve_tenant_context
from tokenflash.routes.model_provider import (
    _assert_provider_egress_allowed,
    _is_provider_default_endpoint,
)
from tokenflash.routes.model_routes import (
    _model_route_visible_to_ctx,
    _my_model_visibility_sql,
)
from tokenflash.schemas.model_provider import (
    CHAT_COMPLETIONS_TYPES,
    ModelProvider,
    ModelProviderTypeEnum,
)
from tokenflash.schemas.model_routes import (
    ModelRoute,
    ModelRouteTarget,
    MyModel,
    TargetStateEnum,
)
from tokenflash.schemas.principals import PrincipalType


@dataclass(frozen=True)
class ProviderUsage:
    provider_id: int
    provider_name: str
    model: str


@dataclass(frozen=True)
class ProviderRequest:
    """Secrets stay in the request coroutine, never in the shared route cache."""

    endpoint: str = field(repr=False)
    path: str = field(repr=False)
    headers: dict = field(repr=False)
    proxy: str | None = field(repr=False)
    timeout: httpx.Timeout
    payload: dict = field(repr=False)


async def external_route_labels(session, routes) -> dict[int, tuple[str, ...]]:
    """Expose only the display names of valid providers behind visible routes."""
    ids = {r.id for r in routes}
    if not ids:
        return {}
    # Keep the external flag even if a target becomes stale. Never return a
    # deleted, disabled or foreign provider's name, or any provider settings.
    statement = (
        select(ModelRouteTarget.route_id, ModelProvider.name)
        .select_from(ModelRouteTarget)
        .join(ModelRoute, ModelRoute.id == ModelRouteTarget.route_id)
        .outerjoin(
            ModelProvider,
            and_(
                ModelProvider.id == ModelRouteTarget.provider_id,
                ModelProvider.owner_principal_id == ModelRoute.owner_principal_id,
                ModelProvider.deleted_at.is_(None),
                ModelRouteTarget.state == TargetStateEnum.ACTIVE,
            ),
        )
        .where(
            ModelRouteTarget.route_id.in_(ids),
            ModelRouteTarget.provider_id.is_not(None),
            ModelRouteTarget.model_id.is_(None),
            ModelRouteTarget.deleted_at.is_(None),
        )
        .distinct()
    )
    labels: dict[int, set[str]] = {}
    for route_id, name in (await session.exec(statement)).all():
        names = labels.setdefault(route_id, set())
        if name and name.strip():
            names.add(name.strip())
    return {k: tuple(sorted(v)) for k, v in labels.items()}


def _unavailable(message="The provider route is not available"):
    return ServiceUnavailableException(message=message, is_openai_exception=True)


async def _visible(session, user, ctx, route):
    if user.is_admin:
        return await _model_route_visible_to_ctx(session, ctx, route)
    if user.kind == PrincipalType.SYSTEM:
        # The benchmark grant is checked by model_allowed_for_user.
        return True
    statement = select(MyModel.id).where(
        MyModel.id == route.id, MyModel.user_id == user.id
    )
    predicate = _my_model_visibility_sql(ctx)
    if predicate is not None:
        statement = statement.where(predicate)
    return (await session.exec(statement.limit(1))).first() is not None


async def prepare_provider_chat(session, request, user, route, target, body):
    """Recheck the tenant, live binding and upstream allowlist before any I/O."""
    if route is None or not target.target_id or not isinstance(body, dict):
        raise _unavailable()
    live = await session.get(ModelRoute, route.id)
    if (
        live is None
        or live.deleted_at is not None
        or live.owner_principal_id is None
        or live.owner_principal_id != route.owner_principal_id
        or live.name != route.name
    ):
        raise _unavailable()
    ctx = await resolve_tenant_context(
        request, user, request.headers.get("x-organization-id"), session=session
    )
    if not await _visible(session, user, ctx, live):
        raise NotFoundException(message="Model not found", is_openai_exception=True)
    binding = await session.get(ModelRouteTarget, target.target_id)
    if (
        binding is None
        or binding.deleted_at is not None
        or binding.state != TargetStateEnum.ACTIVE
        or binding.route_id != live.id
        or binding.model_id is not None
        or binding.provider_id != target.provider_id
        or not binding.overridden_model_name
        or binding.overridden_model_name != target.overridden_model_name
    ):
        raise _unavailable()
    provider = await session.get(ModelProvider, binding.provider_id)
    upstream = binding.overridden_model_name
    if (
        provider is None
        or provider.deleted_at is not None
        or provider.owner_principal_id != live.owner_principal_id
        or not any(m.name == upstream for m in provider.models or [])
    ):
        raise _unavailable()
    dispatch = await _build_request(provider, upstream, body)
    request.state.inference_provider = ProviderUsage(
        provider.id, provider.name, upstream
    )
    request.state.model_route_id = live.id
    access = getattr(request.state, "inference_access", None)
    if access is not None:
        access.update(model_route_id=live.id, provider_id=provider.id)
    return dispatch


async def _build_request(provider, upstream, body):
    config = provider.config
    if not config or config.type not in CHAT_COMPLETIONS_TYPES:
        raise _unavailable("This provider does not support native Chat Completions")
    endpoint, path = config.get_chat_url()
    if (
        not endpoint
        or not path
        or not path.startswith("/")
        or path.startswith("//")
        or urlsplit(endpoint).scheme not in {"http", "https"}
        or urlsplit(endpoint).username is not None
    ):
        raise _unavailable()
    await _assert_provider_egress_allowed(
        None if _is_provider_default_endpoint(config, endpoint) else endpoint,
        provider.proxy_url,
    )
    # No inbound Cookie, Authorization, tenant, internal or tracing headers.
    tokens = [t for t in provider.api_tokens or () if t and t.strip()]
    if not tokens and config.type != ModelProviderTypeEnum.OLLAMA:
        raise _unavailable("The provider requires a configured API key")
    headers = config.get_chat_headers(random.choice(tokens) if tokens else None)
    payload = {**body, "model": upstream}
    if payload.get("stream"):
        options = payload.get("stream_options")
        payload["stream_options"] = {
            **(options if isinstance(options, dict) else {}),
            "include_usage": True,
        }
    return ProviderRequest(
        endpoint,
        path,
        headers,
        provider.proxy_url,
        httpx.Timeout(
            provider.timeout, connect=provider.proxy_timeout or provider.timeout
        ),
        payload,
    )


def _failure(status, started=False):
    # An upstream 401 must not invalidate the caller's TokenFlash session.
    reason = {
        400: "The provider rejected the request parameters",
        401: "The provider rejected its configured API key",
        402: "Insufficient provider balance",
        403: "The provider denied access to this model",
        404: "The provider model or endpoint is unavailable",
        422: "The provider rejected the request parameters",
        429: "The provider rate limit was reached",
        504: "The provider request timed out",
    }.get(status, "The provider could not complete this request")
    error = {"error": {"type": "provider_error", "code": status, "message": reason}}
    encoded = json.dumps(error, separators=(",", ":")).encode()
    if started:
        return b"data: " + encoded + b"\n\ndata: [DONE]\n\n", {}, 502
    public = status if status in (400, 402, 422, 429, 503, 504) else 502
    return encoded, {"content-type": "application/json"}, public


async def _events(response):
    # HTTP transport chunks need not line up with either UTF-8 or SSE boundaries.
    # The shared usage middleware consumes complete, normalized event frames.
    async for line in response.aiter_lines():
        if not line.startswith("data:"):
            continue
        value = line[5:].strip()
        if not value:
            continue
        if value == "[DONE]":
            yield b"data: [DONE]\n\n"
            return
        parsed = json.loads(value)
        if not isinstance(parsed, dict) or parsed.get("error"):
            raise ValueError("Provider rejected a streaming request")
        yield b"data: " + value.encode() + b"\n\n"
    raise ValueError("Incomplete provider response")


async def provider_chunks(dispatch):
    """Keep the upstream alive for the stream and never forward error bodies."""
    started = False
    try:
        async with httpx.AsyncClient(
            base_url=dispatch.endpoint,
            proxy=dispatch.proxy,
            timeout=dispatch.timeout,
            follow_redirects=False,
        ) as client:
            async with client.stream(
                "POST", dispatch.path, headers=dispatch.headers, json=dispatch.payload
            ) as response:
                if response.status_code != 200:
                    yield _failure(response.status_code)
                    return
                media = (
                    response.headers.get("content-type", "")
                    .partition(";")[0]
                    .strip()
                    .lower()
                )
                if dispatch.payload.get("stream") and media == "text/event-stream":
                    async for event in _events(response):
                        started = True
                        yield event, {"content-type": "text/event-stream"}, 200
                    return
                if media != "application/json":
                    raise ValueError("Unexpected provider response")
                raw = await response.aread()
                data = json.loads(raw)
                if (
                    not isinstance(data, dict)
                    or data.get("error")
                    or not data.get("choices")
                ):
                    raise ValueError("Invalid provider response")
                yield raw, {"content-type": "application/json"}, 200
    except httpx.TimeoutException:
        yield _failure(504, started)
    except (httpx.HTTPError, ValueError, OSError):
        yield _failure(502, started)
