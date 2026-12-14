"""Unregistered same-origin browser lab router. Never include in production."""

import asyncio
import json
import re
from dataclasses import dataclass
from typing import AsyncContextManager, Awaitable, Callable, Optional, Tuple
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from starlette.responses import JSONResponse, Response
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.auth import SESSION_COOKIE_NAME, authenticate_request
from gpustack.api.exceptions import HTTPException as GPUHTTPException
from gpustack.api.workspace_browser_stream_response import (
    WorkspaceBrowserStreamResponse,
)
from gpustack.api.workspace_inference import (
    CanonicalRoute,
    authorize_canonical_workspace_route,
    resolve_authenticated_workspace,
)
from gpustack.api.workspace_route_lookup import resolve_published_workspace_route
from gpustack.api.workspace_target_lookup import select_workspace_local_target
from gpustack.api.workspace_sse_capture import BoundWorkerSSE
from gpustack.api.workspace_sse_terminal import StreamProfile
from gpustack.api.workspace_stream_projection import project_workspace_worker_stream
from gpustack.api.workspace_terminal_receipt import (
    ObservedWorkerReply,
    PilotAttempt,
    PilotTerminalStatus,
    validate_workspace_terminal,
)
from gpustack.api.workspace_worker_binding import (
    DedicatedPilotPolicy,
    bind_dedicated_workspace_worker,
)
from gpustack.schemas.model_usage import OperationEnum
from gpustack.schemas.principals import OrgRole, Principal, PrincipalType
from gpustack.server.workspace_usage_bridge import WorkspaceUsageNotAdmitted
from gpustack.server.workspace_usage_journal import JournalConflict

_PREFIX = "/v2/workspace-playground-lab"
_MAX_BODY = 16 * 1024
_MAX_PROMPT = 4096
_MAX_MODELS = 16
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
SUBMISSION_HEADER = "x-workspace-submission-id"
_SUBMISSION_UUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
)
_JWT = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


@dataclass(frozen=True)
class LabModel:
    organization_id: int
    published_id: str
    label: str
    engine_model: str
    policy: DedicatedPilotPolicy


@dataclass(frozen=True)
class LabSettings:
    enabled: bool = False
    trusted_origin: Optional[str] = None
    models: Tuple[LabModel, ...] = ()
    streaming_enabled: bool = False


class _Reject(Exception):
    def __init__(self, status: int):
        super().__init__(status)
        self.status = status


def _header(request, name):
    values = request.headers.getlist(name)
    if len(values) > 1:
        raise _Reject(400)
    return values[0] if values else None


def _browser_and_session(request, origin, scheme, host):
    if _header(request, "host") != host or request.scope.get("scheme") != scheme:
        raise _Reject(403)
    actual_origin = _header(request, "origin")
    if actual_origin is not None and actual_origin != origin:
        raise _Reject(403)
    if request.method == "POST" and actual_origin != origin:
        raise _Reject(403)
    # A normal same-origin fetch GET need not send Origin; Fetch Metadata
    # supplies its browser context. Cross-site and direct navigation fail.
    if _header(request, "sec-fetch-site") != "same-origin":
        raise _Reject(403)
    if any(
        request.headers.getlist(name)
        for name in ("authorization", "proxy-authorization", "x-api-key")
    ):
        raise _Reject(401)
    org_scope = _header(request, "x-organization-id")
    if org_scope is None or not re.fullmatch(r"[1-9][0-9]{0,9}", org_scope):
        raise _Reject(400)
    if int(org_scope) > 2**31 - 1:
        raise _Reject(400)
    return _session_cookie(request)


def _session_cookie(request):
    raw = _header(request, "cookie")
    if not raw or len(raw) > 8192:
        raise _Reject(401)
    matches = []
    for item in raw.split(";"):
        key, sep, value = item.strip().partition("=")
        if sep and key.strip() == SESSION_COOKIE_NAME:
            matches.append(value)
    if len(matches) != 1 or not _JWT.fullmatch(matches[0]):
        raise _Reject(401)
    return matches[0]


def _unique_pairs(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError("duplicate JSON")
        obj[key] = value
    return obj


async def _read_body(request):
    mime = _header(request, "content-type")
    if mime not in ("application/json", "application/json; charset=utf-8"):
        raise _Reject(415)
    if _header(request, "content-encoding") is not None:
        raise _Reject(415)
    length = _header(request, "content-length")
    if length is not None and not re.fullmatch(r"[0-9]{1,7}", length):
        raise _Reject(400)
    if length is not None and int(length) > _MAX_BODY:
        raise _Reject(413)
    body = bytearray()
    async for chunk in request.stream():
        if len(chunk) > _MAX_BODY - len(body):
            raise _Reject(413)
        body.extend(chunk)
    if length is not None and int(length) != len(body):
        raise _Reject(400)
    return body


async def _read_object(request, fields):
    body = await _read_body(request)
    try:
        obj = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_pairs)
        if type(obj) is not dict or obj.keys() != fields:
            raise ValueError
        model = obj["model"]
        if type(model) is not str or not 0 < len(model) <= 255:
            raise ValueError
        model.encode("utf-8", errors="strict")
        if "prompt" in fields:
            prompt = obj["prompt"]
            if (
                type(prompt) is not str
                or not 0 < len(prompt) <= _MAX_PROMPT
                or not prompt.strip()
            ):
                raise ValueError
            prompt.encode("utf-8", errors="strict")
    except (ValueError, RecursionError):
        raise _Reject(400) from None
    return obj


def _submission_key(request):
    raw = _header(request, SUBMISSION_HEADER)
    if raw is None or _SUBMISSION_UUID.fullmatch(raw) is None:
        raise _Reject(400)
    return UUID(raw)


async def _fresh_scope(request, cookie, session):
    # Same transport metadata and installed auth hooks, but never reuse
    # request.state.user, api_key or TenantContext (including after I/O).
    fresh = Request({**request.scope, "state": {}}, request.receive)
    actor = await authenticate_request(fresh, cookie_token=cookie, session=session)
    if (
        actor.kind != PrincipalType.USER
        or getattr(fresh.state, "api_key", None) is not None
    ):
        raise _Reject(401)
    # JWT verification can use the legacy cached username lookup.
    current = (
        await session.exec(
            select(Principal)
            .where(
                Principal.id == actor.id,
                Principal.name == actor.name,
                Principal.kind == PrincipalType.USER,
                Principal.is_active.is_(True),
                Principal.deleted_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if current is None:
        raise _Reject(401)
    scope = await resolve_authenticated_workspace(
        request=fresh,
        actor=current,
        operation=OperationEnum.CHAT_COMPLETION,
        session=session,
    )
    if scope.current_is_personal_scope or scope.org_role not in (
        OrgRole.OWNER,
        OrgRole.MEMBER,
    ):
        raise _Reject(403)
    return scope


def _identity(vetted):
    active = vetted.active_target
    return (
        active.decision,
        active.route_target_id,
        active.model_id,
        vetted.model_instance_id,
        vetted.worker_id,
        vetted.worker_principal_id,
        vetted.cluster_id,
    )


def _validated_settings(settings):
    origin = settings.trusted_origin
    if not origin:
        raise ValueError("enabled lab requires an exact trusted origin")
    parsed = urlsplit(origin)
    local_http = parsed.scheme == "http" and parsed.hostname in (
        "localhost",
        "127.0.0.1",
        "::1",
    )
    if (
        (parsed.scheme != "https" and not local_http)
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or origin != f"{parsed.scheme}://{parsed.netloc}"
        or any(char in origin for char in ",\\ \t\r\n")
    ):
        raise ValueError("invalid trusted lab origin")
    _ = parsed.port  # fail invalid/out-of-range config immediately
    roster = {(row.organization_id, row.published_id): row for row in settings.models}
    if not 0 < len(roster) <= _MAX_MODELS or len(roster) != len(settings.models):
        raise ValueError("configure a unique, bounded operator roster")
    if any(
        type(row.organization_id) is not int
        or row.organization_id <= 0
        or not 0 < len(row.published_id) <= 255
        or not 0 < len(row.label) <= 255
        or not 0 < len(row.engine_model) <= 255
        or row.policy.enabled is not True
        or row.policy.allowed is None
        for row in roster.values()
    ):
        raise ValueError("invalid lab model binding")
    return origin, parsed.scheme, parsed.netloc, roster


def create_workspace_browser_lab_router(
    *,
    open_session: Callable[[], AsyncContextManager[AsyncSession]],
    transport: Callable[[PilotAttempt, str], Awaitable[ObservedWorkerReply]],
    settings: Optional[LabSettings] = None,
    stream_transport: Optional[
        Callable[[PilotAttempt, str], AsyncContextManager[BoundWorkerSSE]]
    ] = None,
) -> APIRouter:
    """Build only for a separate, explicitly opt-in test app.

    Test app must set redirect_slashes=False and mount no generic fallback.
    Transport must be trusted and bound to the supplied attempt and destination;
    this module never performs HTTP, redirect, legacy fallback or usage writes.
    """
    return _create_workspace_browser_router(
        prefix=_PREFIX,
        open_session=open_session,
        transport=transport,
        settings=settings,
        stream_transport=stream_transport,
    )


# These endpoints share the same closed-over, operator-controlled policy and
# authorization function; none accepts an alternate policy from a request.
def _create_workspace_browser_router(  # noqa: C901
    *,
    prefix,
    open_session,
    transport=None,
    settings=None,
    stream_transport=None,
    admission_seconds=None,
    body_seconds=None,
    stream_seconds=None,
    open_submission_review=None,
) -> APIRouter:
    """Shared execution, with service registration and transport supplied separately."""
    config = (
        _validated_settings(settings)
        if settings is not None and settings.enabled is True
        else None
    )
    stream_enabled = (
        config is not None
        and settings.streaming_enabled is True
        and stream_transport is not None
    )
    router = APIRouter(prefix=prefix, include_in_schema=False, redirect_slashes=False)

    async def canonical(session, scope, item, route=None):
        # Status shares exact authorization, but does not consult capacity,
        # placement or worker readiness.
        if route is None:
            route = await resolve_published_workspace_route(session, item.published_id)
        if route is None:
            raise _Reject(404)
        return await authorize_canonical_workspace_route(
            workspace=scope,
            route=route,
            session=session,
            published_name=item.published_id,
        )

    async def authorize(session, scope, item, route=None):
        decision = await canonical(session, scope, item, route)
        active = await select_workspace_local_target(session, decision)
        vetted = (
            None
            if active is None
            else await bind_dedicated_workspace_worker(
                session,
                active,
                policy=item.policy,
            )
        )
        if vetted is None:
            raise _Reject(503)
        return vetted

    async def visible(session, scope, item, route=None):
        try:
            return await authorize(session, scope, item, route)
        except _Reject as exc:
            if exc.status not in (404, 503):
                raise
        except GPUHTTPException as exc:
            if exc.status_code != 404:
                raise
        return None

    async def listing(request, cookie, roster):
        async with open_session() as session:
            scope = await _fresh_scope(request, cookie, session)
            candidates = []
            for (org, _), item in roster.items():
                if org == scope.current_principal_id:
                    vetted = await visible(session, scope, item)
                    if vetted is not None:
                        candidates.append((item, vetted))
        async with open_session() as session:
            exit_scope = await _fresh_scope(request, cookie, session)
            if exit_scope != scope:
                raise _Reject(403)
            items = []
            for item, vetted in candidates:
                checked = await visible(
                    session, exit_scope, item, vetted.active_target.decision.route
                )
                if checked is not None and _identity(checked) == _identity(vetted):
                    items.append({"id": item.published_id, "label": item.label})
        return {"organization_id": scope.current_principal_id, "items": items}

    async def read_object(request, fields):
        try:
            async with asyncio.timeout(body_seconds) as deadline:
                value = await _read_object(request, fields)
            if deadline.expired():
                raise TimeoutError
            return value
        except TimeoutError:
            raise _Reject(408) from None

    async def admit_chat(request, cookie, roster):
        # Validate cookie and org before parsing any client model selector.
        async with open_session() as session:
            scope = await _fresh_scope(request, cookie, session)
        # A recovery client routed to a service without the journal must
        # not quietly start inference outside the durable admission flow.
        if _header(request, SUBMISSION_HEADER) is not None:
            raise _Reject(409)
        body = await read_object(request, {"model", "prompt"})
        model, prompt = body["model"], body["prompt"]
        item = roster.get((scope.current_principal_id, model))
        if item is None:
            raise _Reject(404)
        async with open_session() as session:
            current = await _fresh_scope(request, cookie, session)
            if current != scope:
                raise _Reject(403)
            vetted = await authorize(session, current, item)
        attempt = PilotAttempt(uuid4(), uuid4(), vetted, item.engine_model)
        return scope, model, prompt, item, vetted, attempt

    async def chat(request, cookie, roster):
        scope, model, prompt, item, vetted, attempt = await admit_chat(
            request, cookie, roster
        )
        observation = await transport(attempt, prompt)
        terminal = validate_workspace_terminal(attempt, observation, enabled=True)
        if terminal.status is not PilotTerminalStatus.WORKER_COMPLETED:
            raise _Reject(503)
        async with open_session() as session:
            current = await _fresh_scope(request, cookie, session)
            if current != scope:
                raise _Reject(403)
            rechecked = await authorize(
                session, current, item, vetted.active_target.decision.route
            )
            if _identity(rechecked) != _identity(vetted):
                raise _Reject(503)
        usage = terminal.receipt.usage
        return {
            "organization_id": scope.current_principal_id,
            "model_id": model,
            "text": terminal.text,
            "usage": {
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
            },
        }

    async def stream_chat(request, cookie, roster):
        if not stream_enabled or stream_transport is None:
            raise _Reject(404)
        scope, model, prompt, item, vetted, attempt = await admit_chat(
            request, cookie, roster
        )
        original_route = vetted.active_target.decision.route

        async def authorized(candidate):
            if candidate is not attempt:
                return False
            try:
                async with open_session() as session:
                    current = await _fresh_scope(request, cookie, session)
                    if current != scope:
                        return False
                    current_target = await authorize(
                        session, current, item, original_route
                    )
                    return _identity(current_target) == _identity(vetted)
            except (_Reject, GPUHTTPException):
                return False

        async def project(emit):
            timing = (
                {} if stream_seconds is None else {"timeout_seconds": stream_seconds}
            )
            return await project_workspace_worker_stream(
                attempt,
                currently_authorized=authorized,
                open_bound=lambda candidate: stream_transport(candidate, prompt),
                send_visible=emit,
                enabled=True,
                profile=StreamProfile.OPENAI_CHAT_FINAL_USAGE_V1,
                **timing,
            )

        return WorkspaceBrowserStreamResponse(
            organization_id=scope.current_principal_id, model_id=model, produce=project
        )

    async def submission_entry(request, cookie, roster, operation):
        review = open_submission_review()
        async with open_session() as session:
            initial = await _fresh_scope(request, cookie, session)

        def scoped(workspace):
            return review.scope_for(workspace.actor_id, workspace.current_principal_id)

        async def current_scope():
            async with open_session() as session:
                return scoped(await _fresh_scope(request, cookie, session))

        async def currently_visible(expected):
            async with open_session() as session:
                scope = await _fresh_scope(request, cookie, session)
                if scoped(scope) != expected.scope or scope != initial:
                    return False
                item = roster.get((scope.current_principal_id, expected.model_id))
                if item is None:
                    return False
                try:
                    await canonical(
                        session,
                        scope,
                        item,
                        CanonicalRoute(expected.route, expected.route_owner),
                    )
                except (_Reject, GPUHTTPException):
                    return False
                return True

        guards = {"current_scope": current_scope, "visible": currently_visible}
        if operation == "prepare":
            if _header(request, SUBMISSION_HEADER) is not None:
                raise _Reject(400)
            body = await read_object(request, {"model"})
            item = roster.get((initial.current_principal_id, body["model"]))
            if item is None:
                raise _Reject(404)
            async with open_session() as session:
                latest = await _fresh_scope(request, cookie, session)
                if latest != initial:
                    raise _Reject(403)
                decision = await canonical(session, latest, item)
            binding = review.route_for(
                scoped(initial), decision.route, item.published_id
            )
            key = await review.prepare(binding, **guards)
            return {"ref": str(key)}

        key = _submission_key(request)
        if operation == "status":
            if (
                _header(request, "content-length") not in (None, "0")
                or _header(request, "transfer-encoding") is not None
            ):
                raise _Reject(400)
            try:
                status = await review.status(key, **guards)
            except WorkspaceUsageNotAdmitted:
                # Missing, expired and unauthorized references are
                # indistinguishable to an otherwise authenticated caller.
                raise _Reject(404) from None
            return {"status": status.value}

        binding = await review.route_for_dispatch(key, **guards)
        body = await read_object(request, {"model", "prompt"})
        if body["model"] != binding.model_id or binding.scope != scoped(initial):
            raise _Reject(409)
        item = roster.get((initial.current_principal_id, binding.model_id))
        if item is None:
            raise _Reject(404)
        route = CanonicalRoute(binding.route, binding.route_owner)
        async with open_session() as session:
            latest = await _fresh_scope(request, cookie, session)
            if latest != initial:
                raise _Reject(403)
            vetted = await authorize(session, latest, item, route)

        async def checked(attempt):
            if attempt.target is not vetted:
                return False
            try:
                async with open_session() as session:
                    scope = await _fresh_scope(request, cookie, session)
                    if scope != initial:
                        return False
                    target = await authorize(session, scope, item, route)
                    return _identity(target) == _identity(vetted)
            except (_Reject, GPUHTTPException):
                return False

        return await review.prepare_response(
            key,
            **guards,
            vetted=vetted,
            model_id=binding.model_id,
            engine_model=item.engine_model,
            prompt=body["prompt"],
            currently_authorized=checked,
            stream_transport=stream_transport,
            timeout_seconds=stream_seconds,
        )

    def submission(operation):
        async def endpoint(request, cookie, roster):
            return await submission_entry(request, cookie, roster, operation)

        return endpoint

    async def respond(request, endpoint):
        try:
            if config is None:
                raise _Reject(404)
            origin, scheme, host, roster = config
            cookie = _browser_and_session(request, origin, scheme, host)
            async with asyncio.timeout(admission_seconds) as deadline:
                body = await endpoint(request, cookie, roster)
            if deadline.expired():
                raise TimeoutError
            if isinstance(body, Response):
                return body
            return JSONResponse(body, headers=_NO_STORE)
        except (_Reject, GPUHTTPException) as exc:
            status = exc.status if isinstance(exc, _Reject) else exc.status_code
            if status not in (400, 401, 403, 404, 408, 409, 413, 415, 503):
                status = 503
            return JSONResponse(
                {"error": "Workspace request denied"},
                status_code=status,
                headers=_NO_STORE,
            )
        except (WorkspaceUsageNotAdmitted, JournalConflict):
            return JSONResponse(
                {"error": "Workspace submission unavailable"},
                status_code=409,
                headers=_NO_STORE,
            )
        except Exception:
            return JSONResponse(
                {"error": "Workspace request failed"},
                status_code=503,
                headers=_NO_STORE,
            )

    @router.get("/models")
    async def models_endpoint(request: Request):
        return await respond(request, listing)

    if transport is not None:

        @router.post("/chat")
        async def chat_endpoint(request: Request):
            return await respond(request, chat)

    if stream_enabled and open_submission_review is not None:

        @router.post("/submissions")
        async def prepare_endpoint(request: Request):
            return await respond(request, submission("prepare"))

        @router.get("/submission-status")
        async def status_endpoint(request: Request):
            return await respond(request, submission("status"))

        @router.post("/chat-stream")
        async def recovered_stream_endpoint(request: Request):
            return await respond(request, submission("execute"))

    elif stream_enabled:

        @router.post("/chat-stream")
        async def stream_endpoint(request: Request):
            return await respond(request, stream_chat)

    return router
