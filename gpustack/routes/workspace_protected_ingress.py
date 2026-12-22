"""Explicit operator-only ingress over the existing native execution contract."""

import json
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from starlette.requests import ClientDisconnect

from gpustack.api.auth import cookie_auth, inference_scope
from gpustack.api.exceptions import (
    BadRequestException,
    ForbiddenException,
    NotFoundException,
    ServiceUnavailableException,
    openai_api_error_responses,
)
from gpustack.api.workspace_inference import resolve_authenticated_workspace
from gpustack.api.workspace_route_identity import (
    NativeWorkspaceReviewPolicy,
    NativeWorkspaceRouteIdentity,
    resolve_native_workspace_route_identity,
)
from gpustack.schemas.config import GatewayModeEnum
from gpustack.schemas.model_usage import OperationEnum
from gpustack.schemas.users import User
from gpustack.server.db import async_session
from gpustack.server.deps import CurrentUserDep
from gpustack.server.services import ModelRouteService
from gpustack.server.workspace_native_execution import NativeWorkspaceExecution

PREFIX = "/internal/workspace-protected/v1"
CONTRACT_HEADER = "x-gpustack-workspace-contract"
CONTRACT = "native-review-2"
EXPECTED_ACTOR_HEADER = "x-gpustack-workspace-actor"
_NO_STORE = {"Cache-Control": "no-store", CONTRACT_HEADER: CONTRACT}
_MAX_BODY = 32 * 1024

router = APIRouter(dependencies=[Depends(inference_scope)])


@dataclass(frozen=True)
class ProtectedIngressCell:
    """Trusted local assembly selects one canonical published route."""

    route_name: str
    policy: NativeWorkspaceReviewPolicy
    execution: NativeWorkspaceExecution


def mount_protected_workspace_ingress(
    app: FastAPI,
    *,
    # This trusted local supplier is read again during dispatch. There is no
    # ordinary startup caller and no configuration exposed over HTTP.
    cell: Callable[[], ProtectedIngressCell | None],
    reserved: ProtectedIngressCell,
) -> None:
    if getattr(app.state, "protected_workspace_cell", None) is not None:
        raise ValueError("Protected workspace ingress already mounted")
    # The dedicated deployment owns this immutable reservation until
    # restart/tear-down, even if its execution policy is withdrawn.
    app.state.protected_workspace_reservation = reserved
    app.state.protected_workspace_cell = cell
    app.include_router(
        router,
        prefix=PREFIX,
        responses=openai_api_error_responses,
        include_in_schema=False,
    )


async def deny_reserved_workspace_route(request: Request, name: str) -> None:
    reserved = getattr(request.app.state, "protected_workspace_reservation", None)
    if reserved is None:
        return
    if name == reserved.route_name:
        raise NotFoundException(message="Model not found", is_openai_exception=True)
    async with async_session() as session:
        route = await ModelRouteService(session).resolve_request_route_fresh(name)
    if route is not None and route.id in reserved.policy.route_ids:
        raise NotFoundException(message="Model not found", is_openai_exception=True)


def _unavailable() -> ServiceUnavailableException:
    return ServiceUnavailableException(
        message="Protected workspace review is unavailable", is_openai_exception=True
    )


def _current_cell(request: Request) -> ProtectedIngressCell:
    cfg = getattr(request.app.state, "server_config", None)
    if (
        getattr(cfg, "gateway_mode", None) != GatewayModeEnum.disabled
        or getattr(cfg, "enable_cors", True) is not False
    ):
        raise _unavailable()
    supplier = getattr(request.app.state, "protected_workspace_cell", None)
    cell = supplier() if callable(supplier) else None
    reserved = getattr(request.app.state, "protected_workspace_reservation", None)
    if (
        type(cell) is not ProtectedIngressCell
        or type(reserved) is not ProtectedIngressCell
        or cell.policy.route_ids != reserved.policy.route_ids
        or cell.route_name != reserved.route_name
        or type(cell.policy) is not NativeWorkspaceReviewPolicy
        or cell.policy.enabled is not True
        or type(cell.policy.route_ids) is not frozenset
        or len(cell.policy.route_ids) != 1
        or not all(type(value) is int and value > 0 for value in cell.policy.route_ids)
        or not isinstance(cell.route_name, str)
        or not 0 < len(cell.route_name) <= 256
        or type(cell.execution) is not NativeWorkspaceExecution
        or not cell.execution.protected_ingress_enabled()
    ):
        raise _unavailable()
    return cell


async def _actor(request: Request, user: User, session) -> None:
    if (
        request.headers.getlist(CONTRACT_HEADER) != [CONTRACT]
        or request.headers.get("sec-fetch-site") not in (None, "same-origin")
        # Consistency only: the actual identity always comes from the standard
        # login dependency. Reject before catalog or model I/O if the browser's
        # captured actor no longer agrees with the current JWT.
        or type(user.id) is not int
        or not 0 < user.id <= 2**31 - 1
        or request.headers.getlist(EXPECTED_ACTOR_HEADER) != [str(user.id)]
        or getattr(request.state, "user", None) is not user
        or getattr(request.state, "api_key", None) is not None
        or "authorization" in request.headers
        or "x-api-key" in request.headers
        or not await cookie_auth(request)
    ):
        raise ForbiddenException(
            message="Protected review requires the existing same-origin user session"
        )
    scope = await resolve_authenticated_workspace(
        request=request,
        actor=user,
        operation=OperationEnum.CHAT_COMPLETION,
        session=session,
    )
    if scope.current_is_personal_scope:
        raise ForbiddenException(message="Protected review requires an organization")


async def _route(
    request: Request, user: User, session, cell: ProtectedIngressCell
) -> NativeWorkspaceRouteIdentity | None:
    return await resolve_native_workspace_route_identity(
        request=request,
        user=user,
        route_name=cell.route_name,
        endpoint="chat/completions",
        session=session,
        policy=cell.policy,
    )


def _still_current(request: Request, cell: ProtectedIngressCell) -> bool:
    try:
        return _current_cell(request) is cell
    except ServiceUnavailableException:
        return False


@router.get("/models")
async def protected_models(request: Request, user: CurrentUserDep, response: Response):
    cell = _current_cell(request)
    async with async_session() as session:
        await _actor(request, user, session)
        try:
            identity = await _route(request, user, session, cell)
        except NotFoundException:
            identity = None
    available = identity is not None and await cell.execution.protected_target_ready(
        identity
    )
    if not _still_current(request, cell):
        raise _unavailable()
    response.headers.update(_NO_STORE)
    return {
        "object": "list",
        "data": [{"object": "model", "id": cell.route_name}] if available else [],
    }


def _invalid_body() -> BadRequestException:
    return BadRequestException(
        message="Protected review requires one bounded non-streaming text request",
        is_openai_exception=True,
    )


def _strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


async def _chat_body(request: Request, route_name: str) -> dict:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != (
        "application/json"
    ):
        raise _invalid_body()
    data = bytearray()
    try:
        async for chunk in request.stream():
            if len(data) + len(chunk) > _MAX_BODY:
                raise _invalid_body()
            data.extend(chunk)
        body = json.loads(data.decode("utf-8"), object_pairs_hook=_strict_object)
    except (ValueError, RecursionError, ClientDisconnect):
        raise _invalid_body() from None
    if not isinstance(body, dict) or body.keys() != {
        "model",
        "messages",
        "stream",
        "max_tokens",
    }:
        raise _invalid_body()
    if body["model"] != route_name:
        raise NotFoundException(message="Model not found", is_openai_exception=True)
    messages = body["messages"]
    if (
        body["stream"] is not False
        or type(body["max_tokens"]) is not int
        or not 1 <= body["max_tokens"] <= 128
        or not isinstance(messages, list)
        or len(messages) != 1
        or not isinstance(messages[0], dict)
        or messages[0].keys() != {"role", "content"}
        or messages[0]["role"] != "user"
        or not isinstance(messages[0]["content"], str)
        or not 0 < len(messages[0]["content"]) <= 4096
        or not messages[0]["content"].strip()
    ):
        raise _invalid_body()
    try:
        messages[0]["content"].encode("utf-8")
    except UnicodeError:
        raise _invalid_body() from None
    return body


@router.post("/chat/completions")
async def protected_chat(request: Request, user: CurrentUserDep):
    cell = _current_cell(request)
    async with async_session() as session:
        await _actor(request, user, session)
        identity = await _route(request, user, session, cell)
    if identity is None:
        raise NotFoundException(message="Model not found", is_openai_exception=True)
    body = await _chat_body(request, cell.route_name)
    # Executor repeats current actor/grant and target checks in fresh DB
    # transactions; the extra guard also denies removed/replaced enrollment.
    response, _ = await cell.execution.execute(
        identity,
        body,
        stream=False,
        still_enrolled=lambda: _still_current(request, cell),
    )
    response.headers.update(_NO_STORE)
    return response
