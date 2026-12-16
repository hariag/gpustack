"""Review injection for locally authorized Owner graph writers.

The test harness sets the session flag on an isolated PostgreSQL session.
The runtime does not set it; other Owner graph writers must join the same
gate before exposing an operator setting.
"""

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.exceptions import (
    ConflictException,
    ForbiddenException,
    ServiceUnavailableException,
)
from gpustack.schemas.principals import AuthProviderEnum, Principal, PrincipalType
from gpustack.server.organization_ownership import (
    OwnerRemoval,
    actor_can_still_manage_org,
    actor_is_active_platform_admin,
    has_other_active_platform_admin,
    lock_postgres_ownership_graph,
    organizations_losing_all_owners,
)

OWNER_LIFECYCLE_REVIEW_KEY = "gpustack_owner_lifecycle_review"


async def _acquire_review_writer_gate(session: AsyncSession) -> None:
    if session.new or session.dirty or session.deleted:
        raise RuntimeError("Owner writer gate must be entered before any mutation")
    try:
        connection = await session.connection()
        if connection.dialect.name != "postgresql":
            raise RuntimeError("Owner writer review requires PostgreSQL")
        previous_timeout = (
            await session.execute(text("SELECT current_setting('lock_timeout')"))
        ).scalar_one()
        prior_ms = (
            await session.execute(
                text(
                    "SELECT setting::bigint FROM pg_settings WHERE name = 'lock_timeout'"
                )
            )
        ).scalar_one()
        shorten_timeout = prior_ms == 0 or prior_ms > 1500
        if shorten_timeout:
            await session.execute(text("SET LOCAL lock_timeout TO '1500ms'"))
        await lock_postgres_ownership_graph(session)
        if shorten_timeout:
            await session.execute(
                text("SELECT set_config('lock_timeout', :previous, true)"),
                {"previous": previous_timeout},
            )
    except DBAPIError as exc:
        await session.rollback()
        state = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
        if state in {"55P03", "40001", "40P01"}:
            raise ServiceUnavailableException(
                message="Organization membership is busy. Please retry."
            ) from exc
        raise
    session.expire_all()


async def prepare_organization_membership_write(
    session: AsyncSession,
    ctx,
    org_id: int,
    *,
    already_authorized: bool,
    denial: str,
) -> bool:
    """Fence the original authorization decision before reading write targets."""
    if session.info.get(OWNER_LIFECYCLE_REVIEW_KEY) is not True:
        return False
    if not already_authorized:
        raise ForbiddenException(message=denial)
    actor_id = ctx.user.id
    requested_org_id = ctx.current_principal_id
    was_platform_admin = ctx.is_platform_admin
    await _acquire_review_writer_gate(session)
    if not await actor_can_still_manage_org(
        session,
        actor_id=actor_id,
        requested_org_id=requested_org_id,
        target_org_id=org_id,
        was_platform_admin=was_platform_admin,
    ):
        raise ForbiddenException(message=denial)
    return True


async def prepare_organization_key_creation(session: AsyncSession, ctx) -> None:
    """Recheck organization-scoped issuance inside the review writer gate.

    Keep personal, platform-wide and internal-key flows unchanged. The gate
    is held until the API-key insert commits; no eligibility result is cached.
    """
    if session.info.get(OWNER_LIFECYCLE_REVIEW_KEY) is not True:
        return
    actor_id = ctx.user.id
    org_id = ctx.current_principal_id
    if ctx.user.kind != PrincipalType.USER or org_id is None or actor_id == org_id:
        return

    from gpustack.api.tenant import _resolve_effective_org_role

    was_platform_admin = ctx.is_platform_admin
    had_membership = ctx.org_role is not None
    denial = "Organization scope is no longer available for key creation"

    await _acquire_review_writer_gate(session)
    isolation = await session.execute(text("SHOW transaction_isolation"))
    if isolation.scalar_one() != "read committed":
        raise ServiceUnavailableException(
            message="Organization key creation requires a fresh database snapshot."
        )

    actor = Principal.__table__
    actor_admin = (
        await session.execute(
            select(actor.c.is_admin).where(
                actor.c.id == actor_id,
                actor.c.kind == PrincipalType.USER,
                actor.c.is_active.is_(True),
                actor.c.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if actor_admin is None:
        raise ForbiddenException(message=denial)

    target = await session.execute(
        select(actor.c.id).where(
            actor.c.id == org_id,
            actor.c.kind == PrincipalType.ORG,
            actor.c.is_active.is_(True),
            actor.c.deleted_at.is_(None),
        )
    )
    if target.scalar_one_or_none() is None:
        raise ForbiddenException(message=denial)
    if was_platform_admin and actor_admin:
        return
    if had_membership and await _resolve_effective_org_role(session, actor_id, org_id):
        return
    raise ForbiddenException(message=denial)


async def require_owner_after_membership_removal(
    session: AsyncSession, org_id: int, membership_id: int
) -> None:
    lost = await organizations_losing_all_owners(
        session, OwnerRemoval(org_membership_id=membership_id), org_id=org_id
    )
    if lost:
        raise ConflictException(
            message="Assign another active owner before changing this membership."
        )


async def prepare_group_membership_write(session: AsyncSession, ctx) -> bool:
    """Hold the inter-route gate and recheck the original platform authority."""
    if session.info.get(OWNER_LIFECYCLE_REVIEW_KEY) is not True:
        return False
    denial = "Platform admin permission required"
    if not ctx.is_platform_admin:
        raise ForbiddenException(message=denial)
    actor_id = ctx.user.id
    await _acquire_review_writer_gate(session)
    if not await actor_is_active_platform_admin(session, actor_id=actor_id):
        raise ForbiddenException(message=denial)
    return True


async def require_owner_after_group_removal(
    session: AsyncSession, change: OwnerRemoval
) -> None:
    lost = await organizations_losing_all_owners(session, change)
    if lost:
        raise ConflictException(
            message="Assign another active owner before changing this group or its membership."
        )


async def prepare_authoritative_provider_group_sync(
    session: AsyncSession, user_id: int, provider: AuthProviderEnum
) -> None:
    """Join the review gate without applying a local last-Owner veto.

    The callback has already validated its provider response. Recheck that
    its principal still belongs to that provider after a queued local write.
    Authoritative removals must commit even if the org then needs recovery.
    """
    if session.info.get(OWNER_LIFECYCLE_REVIEW_KEY) is not True:
        return
    await _acquire_review_writer_gate(session)
    user = Principal.__table__
    current_id = (
        await session.execute(
            select(user.c.id).where(
                user.c.id == user_id,
                user.c.kind == PrincipalType.USER,
                user.c.source == provider,
                user.c.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if current_id is None:
        raise ConflictException(
            message="The authentication source changed. Please sign in again."
        )


async def prepare_platform_identity_write(session: AsyncSession, admin) -> bool:
    """Recheck the existing admin authorization under the shared writer gate."""
    if session.info.get(OWNER_LIFECYCLE_REVIEW_KEY) is not True:
        return False
    denial = "Platform admin permission required"
    if admin is None or not admin.is_admin or admin.id is None:
        raise ForbiddenException(message=denial)
    actor_id = admin.id
    await _acquire_review_writer_gate(session)
    if not await actor_is_active_platform_admin(session, actor_id=actor_id):
        raise ForbiddenException(message=denial)
    return True


async def prepare_local_user_write(session: AsyncSession, admin) -> bool:
    return await prepare_platform_identity_write(session, admin)


async def require_recovery_after_local_user_change(
    session: AsyncSession,
    user,
    *,
    removes_existing_access: bool,
    removes_admin_authority: bool,
) -> None:
    if not user.is_active:
        return
    # A new login source is not proof that the same person can sign in.
    # Protect existing recovery paths before discarding local credentials.
    if removes_admin_authority and user.is_admin:
        if not await has_other_active_platform_admin(session, affected_user=user.id):
            raise ConflictException(
                message=(
                    "Assign another active platform administrator "
                    "before changing this account."
                )
            )
    if removes_existing_access:
        lost = await organizations_losing_all_owners(
            session, OwnerRemoval(user_id=user.id)
        )
        if lost:
            raise ConflictException(
                message="Assign another active organization owner before changing this account."
            )
