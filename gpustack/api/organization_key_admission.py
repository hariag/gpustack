"""Review-only check for an already authenticated, explicitly organization-bound key.

This check does not verify a secret, resolve a model, or grant inference access.
It is not registered in the API, gateway or default application path.
"""

from datetime import datetime

from sqlalchemy.orm import aliased
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.schemas.api_keys import ApiKey
from gpustack.schemas.principals import (
    OrgRole,
    Principal,
    PrincipalMembership,
    PrincipalType,
)


async def has_live_organization_key_membership(
    session: AsyncSession,
    *,
    key_id: int,
    authenticated_user_id: int,
    organization_id: int,
    now: datetime,
) -> bool:
    """Read key, owner and current membership in one statement.

    Callers must supply IDs from verified credentials and a trusted clock.
    No cached identity, platform-admin bypass, or organization header decides
    the result. A positive result doesn't replace route or key-scope policy.
    """
    if (
        any(
            type(value) is not int or value <= 0
            for value in (key_id, authenticated_user_id, organization_id)
        )
        or now.utcoffset() is None
    ):
        return False

    actor = aliased(Principal)
    organization = aliased(Principal)
    group = aliased(Principal)
    group_link = aliased(PrincipalMembership)
    member_link = aliased(PrincipalMembership)
    active_roles = (OrgRole.OWNER, OrgRole.MEMBER)

    direct = (
        select(PrincipalMembership.id)
        .where(
            PrincipalMembership.parent_principal_id == organization_id,
            PrincipalMembership.member_principal_id == authenticated_user_id,
            PrincipalMembership.role.in_(active_roles),
            PrincipalMembership.deleted_at.is_(None),
        )
        .exists()
    )
    inherited = (
        select(group_link.id)
        .join(group, group.id == group_link.member_principal_id)
        .join(member_link, member_link.parent_principal_id == group.id)
        .where(
            group_link.parent_principal_id == organization_id,
            group_link.role.in_(active_roles),
            group_link.deleted_at.is_(None),
            group.kind == PrincipalType.GROUP,
            group.deleted_at.is_(None),
            member_link.member_principal_id == authenticated_user_id,
            member_link.deleted_at.is_(None),
        )
        .exists()
    )
    stmt = (
        select(ApiKey.id)
        .join(actor, actor.id == ApiKey.user_id)
        .join(organization, organization.id == ApiKey.owner_principal_id)
        .where(
            ApiKey.id == key_id,
            ApiKey.user_id == authenticated_user_id,
            ApiKey.owner_principal_id == organization_id,
            ApiKey.deleted_at.is_(None),
            (ApiKey.expires_at.is_(None) | (ApiKey.expires_at > now)),
            actor.kind == PrincipalType.USER,
            actor.is_active.is_(True),
            actor.deleted_at.is_(None),
            organization.kind == PrincipalType.ORG,
            organization.deleted_at.is_(None),
            (direct | inherited),
        )
    )
    return (await session.exec(stmt)).one_or_none() == key_id
