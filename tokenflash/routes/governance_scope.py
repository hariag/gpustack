"""Authorization shared by quota and rate-limit management.

An admin's authority and the selected inventory scope are separate. Owners
can manage their own child policies, never the ceilings set on the org.
"""

from typing import Optional

from tokenflash.api.exceptions import ForbiddenException
from tokenflash.api.tenant import _resolve_effective_org_role
from tokenflash.schemas.api_keys import ApiKey
from tokenflash.schemas.model_routes import ModelRoute
from tokenflash.schemas.principals import OrgRole, PrincipalType
from tokenflash.schemas.quotas import QuotaScopeEnum


def policy_scope(ctx) -> Optional[int]:
    if getattr(ctx.user, "kind", None) == PrincipalType.SYSTEM:
        raise ForbiddenException(message="A user account is required")
    selected = ctx.current_principal_id
    if ctx.is_platform_admin:
        return selected
    if (
        selected is not None
        and ctx.org_role == OrgRole.OWNER
        and not getattr(ctx, "current_is_personal_scope", False)
    ):
        return selected
    raise ForbiddenException(
        message="Policy management requires an organization owner or platform admin"
    )


def policy_owner(ctx, payload) -> Optional[int]:
    selected = policy_scope(ctx)
    owner = payload.owner_principal_id
    if payload.scope_type == QuotaScopeEnum.ORGANIZATION:
        if not ctx.is_platform_admin or getattr(
            ctx, "current_is_personal_scope", False
        ):
            raise ForbiddenException(
                message="Only platform admins can set organization policies"
            )
        owner = payload.scope_id
    if selected is not None:
        if owner is not None and owner != selected:
            raise ForbiddenException(message="Policy is outside the selected workspace")
        return selected
    return owner


async def validate_subject(session, ctx, payload, owner):
    """A scoped owner cannot attach a policy to a foreign principal or key."""
    if owner is None:
        return
    scope = payload.scope_type
    if scope == QuotaScopeEnum.USER:
        if getattr(ctx, "current_is_personal_scope", False):
            valid = payload.scope_id == owner
        else:
            valid = (
                await _resolve_effective_org_role(session, payload.scope_id, owner)
                is not None
            )
        if not valid:
            raise ForbiddenException(message="User is outside the selected workspace")
    if scope == QuotaScopeEnum.API_KEY:
        key = await session.get(ApiKey, payload.scope_id)
        if not key or key.deleted_at is not None or key.owner_principal_id != owner:
            raise ForbiddenException(message="Key is outside the selected workspace")
    route_ids = {payload.model_route_id}
    if scope == QuotaScopeEnum.MODEL_ROUTE:
        route_ids.add(payload.scope_id)
    for route_id in route_ids:
        if not route_id:
            continue
        route = await session.get(ModelRoute, route_id)
        if (
            not route
            or route.deleted_at is not None
            or route.owner_principal_id != owner
        ):
            raise ForbiddenException(message="Route is outside the selected workspace")


def ensure_writable(ctx, policy) -> None:
    selected = policy_scope(ctx)
    if selected is not None and policy.owner_principal_id != selected:
        raise ForbiddenException(message="Policy is outside the selected workspace")
    if (
        policy.scope_type == QuotaScopeEnum.ORGANIZATION.value
        and not ctx.is_platform_admin
    ):
        raise ForbiddenException(
            message="Only platform admins can change organization policies"
        )
