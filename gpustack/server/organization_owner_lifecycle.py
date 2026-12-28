"""Private transaction helpers for the organization identity graph."""

from sqlalchemy import text
from sqlalchemy.orm import aliased
from sqlmodel import select

from gpustack.schemas.principals import (
    OrgRole,
    Principal,
    PrincipalMembership,
    PrincipalType,
)


async def lock_identity_topology(session) -> bool:
    """Acquire a transaction-scoped lock before identity-graph discovery."""
    if session.get_bind().dialect.name != "postgresql":
        return False
    # Fixed application-specific, two-int advisory namespace. Lock released
    # by database commit/rollback, including process failure.
    await session.execute(text("SELECT pg_advisory_xact_lock(761144360, 1101)"))
    return True


async def lock_group_organizations(session, group_id: int) -> list[int]:
    """Acquire affected organization rows in stable ID order."""
    edge = aliased(PrincipalMembership)
    stmt = (
        select(Principal.id)
        .join(edge, edge.parent_principal_id == Principal.id)
        .where(
            edge.member_principal_id == group_id,
            edge.deleted_at.is_(None),
            Principal.kind == PrincipalType.ORG,
            Principal.deleted_at.is_(None),
        )
        .order_by(Principal.id)
        .with_for_update(of=Principal)
    )
    return list((await session.exec(stmt)).all())


async def active_owner_ids(session, org_id: int) -> set[int]:
    """Return actual active users on either supported Owner membership path."""
    org_edge = aliased(PrincipalMembership)
    group_edge = aliased(PrincipalMembership)
    group = aliased(Principal)
    owner = select(Principal.id).where(
        Principal.kind == PrincipalType.USER,
        Principal.deleted_at.is_(None),
        Principal.is_active.is_(True),
    )
    direct = owner.join(org_edge, org_edge.member_principal_id == Principal.id)
    inherited = (
        owner.join(group_edge, group_edge.member_principal_id == Principal.id)
        .join(group, group.id == group_edge.parent_principal_id)
        .join(org_edge, org_edge.member_principal_id == group.id)
        .where(
            group_edge.deleted_at.is_(None),
            group.kind == PrincipalType.GROUP,
            group.deleted_at.is_(None),
        )
    )
    shared = (
        org_edge.parent_principal_id == org_id,
        org_edge.role == OrgRole.OWNER,
        org_edge.deleted_at.is_(None),
    )
    stmt = direct.where(*shared).union(inherited.where(*shared))
    return set((await session.exec(stmt)).scalars().all())
