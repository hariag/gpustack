"""Offline contract for a future explicit workspace chat admission path.

Not a FastAPI dependency yet. No gateway, proxy or usage pipeline calls this.
"""

import re
from dataclasses import dataclass
from typing import Optional, Tuple

from fastapi import Request
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.api.exceptions import (
    ForbiddenException,
    BadRequestException,
    NotFoundException,
)
from tokenflash.api.tenant import resolve_tenant_context
from tokenflash.routes.model_routes import (
    _model_route_grant_conditions,
    _my_model_visibility_sql,
)
from tokenflash.schemas.api_keys import ApiKey, PermissionScope
from tokenflash.schemas.model_routes import ModelRoute, MyModel, effective_route_name
from tokenflash.schemas.model_usage import OperationEnum
from tokenflash.schemas.principals import (
    OrgRole,
    Principal,
    PrincipalType,
    get_platform_principal_id,
)


@dataclass(frozen=True)
class CanonicalRoute:
    """A route resolved by the server, never built from untrusted ID headers."""

    id: int
    owner_principal_id: int


@dataclass(frozen=True)
class AuthenticatedWorkspace:
    """Immutable server-only snapshot issued by resolve_authenticated_workspace."""

    actor_id: int
    current_principal_id: int
    current_is_personal_scope: bool
    is_platform_admin: bool
    org_role: Optional[OrgRole]
    operation: OperationEnum
    api_key_id: Optional[int]
    allowed_model_names: Tuple[str, ...]


@dataclass(frozen=True)
class WorkspaceInferenceDecision:
    actor_id: int
    consumer_principal_id: int
    route: CanonicalRoute
    operation: OperationEnum
    api_key_id: Optional[int]


def _explicit_scope(request: Request) -> int:
    raw = request.headers.getlist("x-organization-id")
    if len(raw) != 1 or not re.fullmatch(r"[1-9][0-9]{0,9}", raw[0]):
        raise BadRequestException(
            message="Exactly one valid workspace scope is required"
        )
    value = int(raw[0])
    if value > 2**31 - 1:
        raise BadRequestException(message="Invalid workspace scope")
    return value


def _deny_scope():
    raise ForbiddenException(message="Workspace inference scope is not permitted")


def _deny_model():
    raise NotFoundException(message="Model not found", is_openai_exception=True)


async def resolve_authenticated_workspace(
    *,
    request: Request,
    actor: Principal,
    operation: OperationEnum,
    session: AsyncSession,
) -> AuthenticatedWorkspace:
    """Validate explicit workspace and credential before any model lookup.

    The caller must have authenticated the actor and API key, including expiry
    and revocation. The legacy benchmark exception does not apply here.
    """
    if (
        operation is not OperationEnum.CHAT_COMPLETION
        or actor.kind != PrincipalType.USER
    ):
        _deny_scope()
    selected_id = _explicit_scope(request)
    api_key: Optional[ApiKey] = getattr(request.state, "api_key", None)
    if api_key is not None and (
        api_key.id is None
        or api_key.user_id != actor.id
        or api_key.owner_principal_id != selected_id
        or not {PermissionScope.ALL, PermissionScope.INFERENCE}.intersection(
            api_key.scope or ()
        )
    ):
        _deny_scope()

    ctx = await resolve_tenant_context(
        request, actor, x_organization_id=str(selected_id), session=session
    )
    personal = actor.id == selected_id
    if (
        ctx.user.id != actor.id
        or ctx.user.kind != PrincipalType.USER
        or ctx.is_platform_admin != bool(actor.is_admin)
        or ctx.current_principal_id != selected_id
        or ctx.current_is_personal_scope != personal
        or (
            not personal
            and not ctx.is_platform_admin
            and ctx.org_role not in (OrgRole.OWNER, OrgRole.MEMBER)
        )
    ):
        _deny_scope()

    return AuthenticatedWorkspace(
        actor_id=actor.id,
        current_principal_id=selected_id,
        current_is_personal_scope=personal,
        is_platform_admin=ctx.is_platform_admin,
        org_role=ctx.org_role,
        operation=operation,
        api_key_id=api_key.id if api_key is not None else None,
        allowed_model_names=tuple(api_key.allowed_model_names or ()) if api_key else (),
    )


async def authorize_canonical_workspace_route(
    *,
    workspace: AuthenticatedWorkspace,
    route: CanonicalRoute,
    session: AsyncSession,
    published_name: Optional[str] = None,
) -> WorkspaceInferenceDecision:
    """Intersect a previously authenticated workspace with exact route access."""
    if workspace.is_platform_admin:
        # Match directory visibility only inside the validated explicit scope.
        visibility = _model_route_grant_conditions(workspace)
        if not visibility:
            _deny_scope()
    else:
        partition = _my_model_visibility_sql(workspace)
        if partition is None:
            _deny_scope()
        visibility = [
            select(MyModel.id)
            .where(
                MyModel.id == ModelRoute.id,
                MyModel.owner_principal_id == ModelRoute.owner_principal_id,
                MyModel.user_id == workspace.actor_id,
                partition,
            )
            .exists()
        ]

    # Match exact canonical ID + owner, not a potentially ambiguous model name.
    # Grant and route checks share the same SELECT. No target is contacted here.
    row = (
        await session.exec(
            select(ModelRoute.name, Principal.name)
            .join(Principal, Principal.id == ModelRoute.owner_principal_id)
            .where(
                ModelRoute.id == route.id,
                ModelRoute.owner_principal_id == route.owner_principal_id,
                ModelRoute.deleted_at.is_(None),
                Principal.deleted_at.is_(None),
                Principal.kind == PrincipalType.ORG,
                *visibility,
            )
        )
    ).one_or_none()
    if row is None:
        _deny_model()

    effective_name = effective_route_name(
        row[0],
        row[1],
        route.owner_principal_id == await get_platform_principal_id(session),
    )
    if published_name is not None and published_name != effective_name:
        _deny_model()
    if (
        workspace.allowed_model_names
        and effective_name not in workspace.allowed_model_names
    ):
        _deny_model()

    return WorkspaceInferenceDecision(
        actor_id=workspace.actor_id,
        consumer_principal_id=workspace.current_principal_id,
        route=route,
        operation=workspace.operation,
        api_key_id=workspace.api_key_id,
    )


async def authorize_workspace_inference(
    *,
    request: Request,
    actor: Principal,
    route: CanonicalRoute,
    operation: OperationEnum,
    session: AsyncSession,
) -> WorkspaceInferenceDecision:
    """Offline convenience entry point when the trusted route is already known."""
    workspace = await resolve_authenticated_workspace(
        request=request, actor=actor, operation=operation, session=session
    )
    return await authorize_canonical_workspace_route(
        workspace=workspace, route=route, session=session
    )
