"""Default-closed review seam for binding an actual native inference route.

This module neither authenticates credentials nor dials a worker. It uses the
established native route-name resolution and the existing workspace checks.
The snapshot is not admission or usage evidence.
"""

from dataclasses import dataclass
from typing import FrozenSet, Optional
from uuid import UUID, uuid4

from fastapi import Request
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.api.auth import cookie_auth
from tokenflash.api.exceptions import ForbiddenException
from tokenflash.api.workspace_inference import (
    CanonicalRoute,
    WorkspaceInferenceDecision,
    authorize_canonical_workspace_route,
    resolve_authenticated_workspace,
)
from tokenflash.schemas.model_usage import OperationEnum
from tokenflash.schemas.users import User
from tokenflash.server.services import ModelRouteService


@dataclass(frozen=True)
class NativeWorkspaceReviewPolicy:
    """Operator-issued enrollment by persisted route ID, never a client name."""

    enabled: bool = False
    route_ids: FrozenSet[int] = frozenset()


@dataclass(frozen=True)
class NativeWorkspaceRouteIdentity:
    """One authenticated native route decision, not a dispatch attempt."""

    operation_id: UUID
    decision: WorkspaceInferenceDecision


async def resolve_native_workspace_route_identity(
    *,
    request: Request,
    user: User,
    route_name: str,
    endpoint: str,
    session: AsyncSession,
    policy: Optional[NativeWorkspaceReviewPolicy],
) -> Optional[NativeWorkspaceRouteIdentity]:
    """Identify an enrolled route by the exact uncached native resolver.

    None means ordinary handling, not authorization. If a route is enrolled,
    any error propagates; never retry in the legacy path after a policy denial.
    Call only after the current user's standard inference dependencies passed.
    """
    if (
        type(policy) is not NativeWorkspaceReviewPolicy
        or policy.enabled is not True
        or not policy.route_ids
    ):
        return None
    route = await ModelRouteService(session).resolve_request_route_fresh(route_name)
    if route is None or route.id not in policy.route_ids:
        return None
    if endpoint != "chat/completions":
        raise ForbiddenException(message="Workspace review supports chat only")
    # Keys retain old behavior on every non-enrolled route. Enrollment of a
    # key-using route is unsupported; do not replace the key with a cookie or
    # allow the selected organization header to prevail over the verified key.
    if (
        getattr(request.state, "user", None) is not user
        or getattr(request.state, "api_key", None) is not None
        or "Authorization" in request.headers
        or "X-API-Key" in request.headers
        or not await cookie_auth(request)
    ):
        raise ForbiddenException(
            message="Workspace review requires an existing user session"
        )
    scope = await resolve_authenticated_workspace(
        request=request,
        actor=user,
        operation=OperationEnum.CHAT_COMPLETION,
        session=session,
    )
    if scope.current_is_personal_scope:
        raise ForbiddenException(message="Workspace review requires an organization")
    decision = await authorize_canonical_workspace_route(
        workspace=scope,
        route=CanonicalRoute(route.id, route.owner_principal_id),
        session=session,
        published_name=route_name,
    )
    return NativeWorkspaceRouteIdentity(uuid4(), decision)
