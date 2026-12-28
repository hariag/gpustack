"""Durable organization Owner recovery on authoritative account suspension."""

from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import aliased
from sqlmodel import select

from gpustack.schemas.principals import (
    OrgRole,
    Principal,
    PrincipalMembership,
    PrincipalType,
)
from gpustack.server.organization_owner_lifecycle import active_owner_ids


async def lock_owner_organizations(session, user_id: int) -> list[int]:
    """Discover both Owner paths while holding the shared topology lock."""
    edge = aliased(PrincipalMembership)
    links = aliased(PrincipalMembership)
    group = aliased(Principal)
    direct = select(edge.parent_principal_id).where(
        edge.member_principal_id == user_id,
        edge.role == OrgRole.OWNER,
        edge.deleted_at.is_(None),
    )
    inherited = (
        select(edge.parent_principal_id)
        .join(group, group.id == edge.member_principal_id)
        .join(links, links.parent_principal_id == group.id)
        .where(
            group.kind == PrincipalType.GROUP,
            group.deleted_at.is_(None),
            links.member_principal_id == user_id,
            links.deleted_at.is_(None),
            edge.role == OrgRole.OWNER,
            edge.deleted_at.is_(None),
        )
    )
    stmt = (
        select(Principal.id)
        .where(
            Principal.id.in_(direct.union(inherited)),
            Principal.kind == PrincipalType.ORG,
            Principal.deleted_at.is_(None),
        )
        .order_by(Principal.id)
        .with_for_update()
    )
    return list((await session.exec(stmt)).all())


async def owner_recovery_required(session, organization_id: int) -> bool:
    if session.get_bind().dialect.name != "postgresql":
        return False
    record = await session.execute(
        text(
            "SELECT 1 FROM org_owner_recovery_state WHERE organization_id = :organization"
        ),
        {"organization": organization_id},
    )
    return record.scalar_one_or_none() is not None


async def record_lost_owners(session, organization_ids, *, actor_id, subject_id):
    """Call after the authority change is flushed, before the one commit."""
    for org_id in organization_ids:
        if await active_owner_ids(session, org_id):
            continue
        if await owner_recovery_required(session, org_id):
            continue
        values = {
            "organization": org_id,
            "actor": actor_id,
            "subject": subject_id,
            "created_at": datetime.now(timezone.utc),
        }
        episode = await session.execute(
            text(
                """INSERT INTO org_owner_recovery_audit
                (organization_id, episode, actor_user_id, subject_user_id, cause, created_at)
                SELECT :organization, COALESCE(MAX(episode), 0) + 1,
                       :actor, :subject, 'account_deactivated', :created_at
                FROM org_owner_recovery_audit WHERE organization_id = :organization
                RETURNING episode"""
            ),
            values,
        )
        await session.execute(
            text(
                """INSERT INTO org_owner_recovery_state (organization_id, open_episode)
                VALUES (:organization, :episode)"""
            ),
            {"organization": org_id, "episode": episode.scalar_one()},
        )
