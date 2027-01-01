"""CRUD API for inference rate limit policies."""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Query, Request
from sqlalchemy import func
from sqlmodel import select

from tokenflash.api.exceptions import (
    ConflictException,
    NotFoundException,
)
from tokenflash.api.management_audit import ManagementAudit
from tokenflash.routes.governance_scope import (
    ensure_writable,
    policy_owner,
    policy_scope,
    validate_subject,
)
from tokenflash.schemas.common import DatabaseId, Pagination
from tokenflash.schemas.rate_limits import (
    RateLimitPoliciesPublic,
    RateLimitPolicy,
    RateLimitPolicyCreate,
    RateLimitPolicyPublic,
    RateLimitPolicyUpdate,
)
from tokenflash.server.deps import PlatformAdminDep, SessionDep, TenantContextDep
from tokenflash.server.rate_limit_service import (
    broadcast_rate_limit_invalidation,
    is_distributed_rate_limit_enabled,
    refresh_rate_limit_cache,
)

router = APIRouter()

_PAGE_QUERY = Query(default=1, ge=1)
_PER_PAGE_QUERY = Query(default=50, ge=1, le=200)


def _to_public(policy: RateLimitPolicy) -> RateLimitPolicyPublic:
    return RateLimitPolicyPublic(
        id=policy.id,
        owner_principal_id=policy.owner_principal_id,
        scope_type=policy.scope_type,
        scope_id=policy.scope_id,
        model_route_id=policy.model_route_id,
        rpm=policy.rpm,
        tpm=policy.tpm,
        max_concurrent_requests=policy.max_concurrent_requests,
        window_seconds=int(getattr(policy, "window_seconds", 60) or 60),
        enabled=policy.enabled,
        description=policy.description,
        created_by=policy.created_by,
        distributed=is_distributed_rate_limit_enabled(),
        created_at=policy.created_at,
        updated_at=policy.updated_at,
    )


@router.get("", response_model=RateLimitPoliciesPublic)
async def list_rate_limits(
    session: SessionDep,
    ctx: TenantContextDep,
    page: int = _PAGE_QUERY,
    perPage: int = _PER_PAGE_QUERY,
    scope_type: Optional[str] = None,
    scope_id: Optional[DatabaseId] = None,
) -> RateLimitPoliciesPublic:
    tenant_scope = policy_scope(ctx)
    stmt = select(RateLimitPolicy).where(RateLimitPolicy.deleted_at.is_(None))
    if tenant_scope is not None:
        stmt = stmt.where(RateLimitPolicy.owner_principal_id == tenant_scope)
    if scope_type:
        stmt = stmt.where(RateLimitPolicy.scope_type == scope_type)
    if scope_id is not None:
        stmt = stmt.where(RateLimitPolicy.scope_id == scope_id)
    total = int(
        (await session.exec(select(func.count()).select_from(stmt.subquery()))).one()
        or 0
    )
    rows = (
        await session.exec(
            stmt.order_by(RateLimitPolicy.id.desc())
            .offset((page - 1) * perPage)
            .limit(perPage)
        )
    ).all()
    return RateLimitPoliciesPublic(
        items=[_to_public(r) for r in rows],
        pagination=Pagination(
            page=page,
            perPage=perPage,
            total=total,
            totalPage=(total + perPage - 1) // perPage if total else 0,
        ),
    )


@router.get("/gateway-spec")
async def get_rate_limit_gateway_spec(
    session: SessionDep,
    admin: PlatformAdminDep,
) -> dict:
    """Return the rendered Higress ``key-rate-limit`` plugin spec."""
    from tokenflash.gateway.rate_limit import build_higress_rate_limit_spec

    scope = policy_scope(admin)
    stmt = select(RateLimitPolicy).where(
        RateLimitPolicy.deleted_at.is_(None),
        RateLimitPolicy.enabled.is_(True),
    )
    if scope is not None:
        stmt = stmt.where(RateLimitPolicy.owner_principal_id == scope)
    rows = (await session.exec(stmt)).all()
    return build_higress_rate_limit_spec(list(rows))


@router.post("", response_model=RateLimitPolicyPublic, status_code=201)
async def create_rate_limit(
    payload: RateLimitPolicyCreate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> RateLimitPolicyPublic:
    owner_org = policy_owner(ctx, payload)
    await validate_subject(session, ctx, payload, owner_org)
    route_id = payload.model_route_id or 0
    with ManagementAudit(ctx, "rate_limit.create", request) as audit:
        audit.bind_tenant(owner_org)
        dup = (
            await session.exec(
                select(RateLimitPolicy).where(
                    RateLimitPolicy.scope_type == payload.scope_type.value,
                    RateLimitPolicy.scope_id == payload.scope_id,
                    RateLimitPolicy.model_route_id == route_id,
                )
            )
        ).first()
        if dup is not None and dup.deleted_at is None:
            raise ConflictException(
                message="Rate limit policy already exists for this scope"
            )
        if dup is not None:
            policy = dup
            policy.deleted_at = None
            policy.owner_principal_id = owner_org
            policy.rpm = payload.rpm
            policy.tpm = payload.tpm
            policy.max_concurrent_requests = payload.max_concurrent_requests
            policy.window_seconds = payload.window_seconds
            policy.enabled = payload.enabled
            policy.description = payload.description
            policy.created_by = getattr(ctx.user, "id", None)
        else:
            policy = RateLimitPolicy(
                owner_principal_id=owner_org,
                scope_type=payload.scope_type.value,
                scope_id=payload.scope_id,
                model_route_id=route_id,
                rpm=payload.rpm,
                tpm=payload.tpm,
                max_concurrent_requests=payload.max_concurrent_requests,
                window_seconds=payload.window_seconds,
                enabled=payload.enabled,
                description=payload.description,
                created_by=getattr(ctx.user, "id", None),
            )
        session.add(policy)
        await session.commit()
        await session.refresh(policy)
        await broadcast_rate_limit_invalidation()
        await refresh_rate_limit_cache(session)
        audit.record("created", resource=policy)
        return _to_public(policy)


@router.put("/{policy_id}", response_model=RateLimitPolicyPublic)
async def update_rate_limit(
    policy_id: int,
    payload: RateLimitPolicyUpdate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> RateLimitPolicyPublic:
    policy_scope(ctx)
    with ManagementAudit(ctx, "rate_limit.update", request) as audit:
        policy = await session.get(RateLimitPolicy, policy_id)
        if policy is None or policy.deleted_at is not None:
            raise NotFoundException(message=f"Rate limit policy {policy_id} not found")
        ensure_writable(ctx, policy)
        audit.bind_tenant(policy.owner_principal_id)
        if payload.rpm is not None:
            policy.rpm = payload.rpm
        if payload.tpm is not None:
            policy.tpm = payload.tpm
        if payload.max_concurrent_requests is not None:
            policy.max_concurrent_requests = payload.max_concurrent_requests
        if payload.window_seconds is not None:
            policy.window_seconds = payload.window_seconds
        if payload.enabled is not None:
            policy.enabled = payload.enabled
        if payload.description is not None:
            policy.description = payload.description
        session.add(policy)
        await session.commit()
        await session.refresh(policy)
        await broadcast_rate_limit_invalidation()
        await refresh_rate_limit_cache(session)
        audit.record("updated", resource=policy)
        return _to_public(policy)


@router.delete("/{policy_id}", status_code=204)
async def delete_rate_limit(
    policy_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> None:
    policy_scope(ctx)
    with ManagementAudit(ctx, "rate_limit.delete", request) as audit:
        policy = await session.get(RateLimitPolicy, policy_id)
        if policy is None or policy.deleted_at is not None:
            raise NotFoundException(message=f"Rate limit policy {policy_id} not found")
        ensure_writable(ctx, policy)
        audit.bind_tenant(policy.owner_principal_id)
        policy.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(policy)
        await session.commit()
        await broadcast_rate_limit_invalidation()
        await refresh_rate_limit_cache(session)
        audit.record("deleted", resource=policy)
