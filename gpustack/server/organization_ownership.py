"""Transaction primitives for defensive organization-owner handoff.

Keep these predicates aligned with effective USER roles; GROUP is a route to
an owner, never an owner identity. A local mutation can reject an owner loss.
An authoritative identity-provider update must use the same ordering, but
must never keep a stale role to satisfy this check.
"""

from dataclasses import dataclass

from sqlalchemy import Integer, cast, exists, func, literal, select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.schemas.principals import (
    OrgRole,
    Principal,
    PrincipalMembership,
    PrincipalType,
)

# A namespaced, database-local lock for short identity graph writes.
# Do not hold it while contacting an IdP, rendering UI, or running inference.
_LOCK_NAMESPACE = 0x4750534F
_LOCK_OWNER_GRAPH = 1


async def lock_postgres_ownership_graph(session: AsyncSession) -> None:
    """Order writers until transaction end; subsequent reads must be current."""
    connection = await session.connection()
    if (
        connection.dialect.name != "postgresql"
        or await connection.get_isolation_level() != "READ COMMITTED"
    ):
        raise RuntimeError("Owner graph mutation requires PostgreSQL READ COMMITTED")
    await session.execute(
        select(func.pg_advisory_xact_lock(_LOCK_NAMESPACE, _LOCK_OWNER_GRAPH))
    )


@dataclass(frozen=True)
class OwnerRemoval:
    org_membership_id: int | None = None
    group_id: int | None = None
    group_membership_id: int | None = None
    user_id: int | None = None

    def selector(self) -> tuple[str, int]:
        chosen = [
            (name, value)
            for name, value in (
                ("org_membership_id", self.org_membership_id),
                ("group_id", self.group_id),
                ("group_membership_id", self.group_membership_id),
                ("user_id", self.user_id),
            )
            if value is not None
        ]
        if len(chosen) != 1:
            raise ValueError("One organization owner removal target is required")
        return chosen[0]


def _owner_paths(org_id: int | None = None):
    principal = Principal.__table__
    org = principal.alias("owner_org")
    group = principal.alias("owner_group")
    user = principal.alias("owner_user")
    org_link = PrincipalMembership.__table__.alias("org_owner_edge")
    group_link = PrincipalMembership.__table__.alias("group_user_edge")
    columns = (org.c.id.label("org_id"), org_link.c.id.label("org_membership_id"))
    common = (
        org.c.kind == PrincipalType.ORG,
        org.c.is_active.is_(True),
        org.c.deleted_at.is_(None),
        org_link.c.role == OrgRole.OWNER,
        org_link.c.deleted_at.is_(None),
        user.c.kind == PrincipalType.USER,
        user.c.is_active.is_(True),
        user.c.deleted_at.is_(None),
    )
    if org_id is not None:
        common += (org.c.id == org_id,)
    direct = (
        select(
            *columns,
            cast(literal(None), Integer).label("group_id"),
            cast(literal(None), Integer).label("group_membership_id"),
            user.c.id.label("user_id"),
        )
        .select_from(
            org.join(org_link, org_link.c.parent_principal_id == org.c.id).join(
                user, user.c.id == org_link.c.member_principal_id
            )
        )
        .where(*common)
    )
    inherited = (
        select(*columns, group.c.id, group_link.c.id, user.c.id)
        .select_from(
            org.join(org_link, org_link.c.parent_principal_id == org.c.id)
            .join(group, group.c.id == org_link.c.member_principal_id)
            .join(group_link, group_link.c.parent_principal_id == group.c.id)
            .join(user, user.c.id == group_link.c.member_principal_id)
        )
        .where(
            *common,
            group.c.kind == PrincipalType.GROUP,
            group.c.deleted_at.is_(None),
            group_link.c.deleted_at.is_(None),
        )
    )
    return direct.union_all(inherited).cte("effective_org_owner_paths")


async def organizations_losing_all_owners(
    session: AsyncSession, change: OwnerRemoval, *, org_id: int | None = None
) -> tuple[int, ...]:
    """Return only active orgs transitioning from >=1 effective owner to zero.

    The caller must hold the shared writer gate and keep this check in the
    same transaction as its mutation. Alternate paths to the same user and
    independent owners both satisfy the invariant. Legacy empty organizations
    are not newly stranded. This does not authenticate users at their IdP.
    """
    field, value = change.selector()
    paths = _owner_paths(org_id)
    candidate = paths.alias("affected_owner_path")
    survivor = paths.alias("surviving_owner_path")
    has_survivor = exists(
        select(survivor.c.org_id).where(
            survivor.c.org_id == candidate.c.org_id,
            survivor.c[field].is_distinct_from(value),
        )
    )
    stmt = (
        select(candidate.c.org_id)
        .where(candidate.c[field] == value, ~has_survivor)
        .distinct()
        .order_by(candidate.c.org_id)
    )
    return tuple((await session.execute(stmt)).scalars())


async def _active_actor_admin_bit(
    session: AsyncSession, *, actor_id: int
) -> bool | None:
    user = Principal.__table__
    active_actor = await session.execute(
        select(user.c.is_admin).where(
            user.c.id == actor_id,
            user.c.kind == PrincipalType.USER,
            user.c.is_active.is_(True),
            user.c.deleted_at.is_(None),
        )
    )
    return active_actor.scalar_one_or_none()


async def actor_is_active_platform_admin(
    session: AsyncSession, *, actor_id: int
) -> bool:
    return await _active_actor_admin_bit(session, actor_id=actor_id) is True


async def has_other_active_platform_admin(
    session: AsyncSession, *, affected_user: int
) -> bool:
    user = Principal.__table__
    alternative = select(user.c.id).where(
        user.c.id != affected_user,
        user.c.kind == PrincipalType.USER,
        user.c.is_admin.is_(True),
        user.c.is_active.is_(True),
        user.c.deleted_at.is_(None),
    )
    return (await session.execute(select(exists(alternative)))).scalar_one()


async def actor_can_still_manage_org(
    session: AsyncSession,
    *,
    actor_id: int,
    requested_org_id: int | None,
    target_org_id: int,
    was_platform_admin: bool,
) -> bool:
    """Narrow an already-authorized request after taking the graph gate.

    A cached UI scope or previous role decision never confers current rights.
    Callers must still enforce the original credential and route policy.
    """
    live_admin = await _active_actor_admin_bit(session, actor_id=actor_id)
    if live_admin is None:
        return False
    if was_platform_admin and live_admin:
        return True
    if requested_org_id != target_org_id:
        return False
    paths = _owner_paths()
    result = await session.execute(
        select(
            exists(
                select(paths.c.org_id).where(
                    paths.c.org_id == target_org_id, paths.c.user_id == actor_id
                )
            )
        )
    )
    return bool(result.scalar_one())
