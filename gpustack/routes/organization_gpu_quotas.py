"""Explicit, default-off PostgreSQL management review for organization VRAM."""

from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Path, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlmodel import select

from gpustack.api.auth import SESSION_COOKIE_NAME
from gpustack.api.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from gpustack.api.tenant import _resolve_effective_org_role
from gpustack.schemas.principals import (
    OrgRole,
    Principal,
    PrincipalType,
    platform_principal_id,
)
from gpustack.server.deps import SessionDep, TenantContextDep
from gpustack.server.organization_gpu_footprint import MAX_BYTES
from gpustack.server.organization_gpu_policy import write_gpu_policy
from gpustack.server.organization_gpu_quota_snapshot import read_gpu_policy_snapshot
from gpustack.server.organization_owner_lifecycle import lock_identity_topology

router = APIRouter(include_in_schema=False)
OrgId = Annotated[int, Path(gt=0, le=(1 << 31) - 1)]
ExactAmount = Annotated[str, Field(strict=True, pattern=r"^(0|[1-9][0-9]{0,18})$")]


class GPUQuotaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: ExactAmount
    limit_bytes: ExactAmount

    @field_validator("expected_revision", "limit_bytes")
    @classmethod
    def check_range(cls, value: str) -> str:
        number = int(value)
        if value != str(number) or not 0 <= number <= MAX_BYTES:
            raise ValueError("Value exceeds the supported exact byte or revision range")
        return value


class GPUQuotaView(BaseModel):
    organization_id: int
    revision: ExactAmount
    limit_bytes: ExactAmount | None
    unreleased_reserved_bytes: ExactAmount | None
    stop_observed_unreleased_bytes: ExactAmount | None
    policy_headroom_bytes: ExactAmount | None
    mode: Literal["review-policy-only"] = "review-policy-only"
    enforcement_active: Literal[False] = False


async def _authorize(request, session, ctx, org_id, *, write=False):
    if session.get_bind().dialect.name != "postgresql":
        raise NotFoundException(message="Organization GPU quota review is unavailable")
    if (
        request.headers.getlist("x-organization-id") != [str(org_id)]
        or ctx.current_principal_id != org_id
        or getattr(request.state, "api_key", None) is not None
        or not request.cookies.get(SESSION_COOKIE_NAME)
        or "authorization" in request.headers
        or "x-api-key" in request.headers
        or ctx.user is None
        or ctx.user.id is None
        or ctx.user.kind != PrincipalType.USER
    ):
        raise ForbiddenException(
            message="This review requires an explicit matching organization and a user session"
        )
    if write:
        # Keeps actor membership/deactivation in the existing identity order.
        # This path never acquires Worker or ModelInstance locks.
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
    if actor is None or (
        not actor.is_admin
        and (
            write
            or await _resolve_effective_org_role(session, actor.id, org_id)
            != OrgRole.OWNER
        )
    ):
        raise ForbiddenException(
            message="Insufficient organization GPU quota review permissions"
        )
    org = select(Principal.id).where(
        Principal.id == org_id,
        Principal.id != platform_principal_id(),
        Principal.kind == PrincipalType.ORG,
        Principal.is_active.is_(True),
        Principal.deleted_at.is_(None),
    )
    if write:
        org = org.with_for_update()
    if (await session.exec(org)).first() is None:
        raise NotFoundException(message="Organization not found")
    installed = (
        await session.execute(
            sa.text(
                "SELECT to_regclass('org_gpu_quota_policy') IS NOT NULL "
                "AND to_regclass('org_gpu_quota_lease') IS NOT NULL "
                "AND to_regclass('org_gpu_quota_member') IS NOT NULL"
            )
        )
    ).scalar_one()
    if not installed:
        raise NotFoundException(message="Organization GPU quota review is unavailable")
    return actor.id


async def _view(session, org_id):
    try:
        return GPUQuotaView(**await read_gpu_policy_snapshot(session, org_id=org_id))
    except ValueError as exc:
        raise ConflictException(
            message="Organization GPU quota review requires reconciliation"
        ) from exc


@router.get("/{org_id}", response_model=GPUQuotaView)
async def read_gpu_quota(
    request: Request, session: SessionDep, ctx: TenantContextDep, org_id: OrgId
):
    await _authorize(request, session, ctx, org_id)
    return await _view(session, org_id)


@router.put("/{org_id}", response_model=GPUQuotaView)
async def update_gpu_quota(
    request: Request,
    session: SessionDep,
    ctx: TenantContextDep,
    org_id: OrgId,
    body: GPUQuotaUpdate,
):
    actor_id = await _authorize(request, session, ctx, org_id, write=True)
    expected = int(body.expected_revision)
    if expected == MAX_BYTES:
        raise ConflictException(
            message="Organization GPU quota review revision exhausted"
        )
    # Never adopt an unmanaged, inconsistent or scope-mismatched existing hold.
    await _view(session, org_id)
    updated = await write_gpu_policy(
        session,
        org_id=org_id,
        actor_id=actor_id,
        expected_revision=expected,
        limit_bytes=int(body.limit_bytes),
    )
    if updated is None:
        raise ConflictException(
            message="Organization GPU quota review revision changed"
        )
    result = await _view(session, org_id)
    await session.commit()
    return result
