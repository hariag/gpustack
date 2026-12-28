"""Opt-in PostgreSQL control plane for a daily organization token cap."""

from datetime import date, datetime, timezone
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import select

from gpustack.api.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from gpustack.api.tenant import _resolve_effective_org_role
from gpustack.schemas.principals import OrgRole, Principal, PrincipalType
from gpustack.server.deps import SessionDep, TenantContextDep
from gpustack.server.organization_owner_lifecycle import lock_identity_topology
from gpustack.server.organization_quota import MAX_UNITS
from gpustack.server.organization_token_quota_policy import (
    get_token_policy_snapshot,
    write_token_limit,
)

router = APIRouter(include_in_schema=False)


class TokenLimitUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: Annotated[int, Field(strict=True, ge=0, le=MAX_UNITS)]
    daily_limit: Annotated[int, Field(strict=True, ge=0, le=MAX_UNITS)]


class TokenLimitView(BaseModel):
    organization_id: int
    utc_date: date
    revision: int
    daily_limit: int | None
    settled_tokens: int | None
    open_hold_tokens: int | None
    remaining_for_admission: int | None


async def _authorize(session, ctx, org_id, *, write=False):
    if session.get_bind().dialect.name != "postgresql":
        raise NotFoundException(
            message="Organization quota administration is unavailable"
        )
    if ctx.user is None or ctx.user.id is None or ctx.user.kind != PrincipalType.USER:
        raise ForbiddenException(
            message="Organization quota administration requires a user"
        )
    if write:
        await lock_identity_topology(session)
    actor = (
        await session.exec(
            select(Principal)
            .where(
                Principal.id == ctx.user.id,
                Principal.kind == PrincipalType.USER,
                Principal.deleted_at.is_(None),
                Principal.is_active.is_(True),
            )
            .execution_options(populate_existing=True)
        )
    ).first()
    if actor is None:
        raise ForbiddenException(message="Active organization quota authority required")
    if actor.is_admin:
        if ctx.current_principal_id not in (None, org_id):
            raise ForbiddenException(
                message="Organization quota authorization does not match scope"
            )
    elif (
        write
        or ctx.current_principal_id != org_id
        or await _resolve_effective_org_role(session, actor.id, org_id) != OrgRole.OWNER
    ):
        raise ForbiddenException(message="Insufficient organization quota permission")
    org = select(Principal.id).where(
        Principal.id == org_id,
        Principal.kind == PrincipalType.ORG,
        Principal.deleted_at.is_(None),
    )
    if write:
        org = org.with_for_update()
    if (await session.exec(org)).first() is None:
        raise NotFoundException(message="Organization not found")
    return actor.id


async def _view(session, org_id, now):
    try:
        return await get_token_policy_snapshot(session, org_id=org_id, now=now)
    except ValueError as exc:
        raise ConflictException(
            message="Token quota is awaiting reconciliation"
        ) from exc


@router.get("/{org_id}", response_model=TokenLimitView)
async def read_token_quota(session: SessionDep, ctx: TenantContextDep, org_id: int):
    await _authorize(session, ctx, org_id)
    return await _view(session, org_id, datetime.now(timezone.utc))


@router.put("/{org_id}", response_model=TokenLimitView)
async def update_token_quota(
    session: SessionDep, ctx: TenantContextDep, org_id: int, body: TokenLimitUpdate
):
    actor_id = await _authorize(session, ctx, org_id, write=True)
    now = datetime.now(timezone.utc)
    outcome = await write_token_limit(
        session,
        org_id=org_id,
        expected_revision=body.expected_revision,
        limit=body.daily_limit,
        actor_id=actor_id,
        now=now,
    )
    if outcome is not None:
        raise ConflictException(message=f"Token quota policy conflict: {outcome.value}")
    result = await _view(session, org_id, now)
    await session.commit()
    return result
