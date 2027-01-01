"""CRUD, status, and reset endpoints for hierarchical resource quotas."""

from typing import List, Optional

from fastapi import APIRouter, Query, Request
from sqlalchemy import func
from sqlmodel import select

from tokenflash.api.exceptions import (
    ConflictException,
    InvalidException,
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
from tokenflash.schemas.quotas import (
    QuotaPoliciesPublic,
    QuotaPolicy,
    QuotaPolicyCreate,
    QuotaPolicyPublic,
    QuotaPolicyUpdate,
    QuotaResourceEnum,
    QuotaScopeEnum,
    QuotaStatusItem,
    QuotaStatusResponse,
    QuotaUsageCounter,
)
from tokenflash.server.deps import SessionDep, TenantContextDep
from tokenflash.server.quota_service import (
    MAX_OVERSHOOT_NOTE,
    broadcast_quota_invalidation,
    compute_utilization,
    current_period_key,
    org_model_allocations,
    org_instance_counts,
    refresh_quota_cache,
    reset_policy_counter,
    validate_hierarchy_bounds,
)

router = APIRouter()

_PAGE_QUERY = Query(default=1, ge=1)
_PER_PAGE_QUERY = Query(default=50, ge=1, le=200)


def _enforcement_mode(policy: QuotaPolicy) -> str:
    if policy.resource_type == QuotaResourceEnum.TOKENS.value:
        return "eventual_consistent"
    if not _organization_resource(policy):
        return "unavailable"
    if policy.resource_type == QuotaResourceEnum.GPU_MEMORY_MIB.value:
        return "monitor_only"
    return "exact"


def _to_public(
    policy: QuotaPolicy, counter: Optional[QuotaUsageCounter]
) -> QuotaPolicyPublic:
    pkey = current_period_key(policy.period)
    used = counter.used_value if counter is not None else 0
    reserved = counter.reserved_value if counter is not None else 0
    remaining = max(0, policy.limit_value - (used + reserved))
    return QuotaPolicyPublic(
        id=policy.id,
        owner_principal_id=policy.owner_principal_id,
        scope_type=policy.scope_type,
        scope_id=policy.scope_id,
        resource_type=policy.resource_type,
        period=policy.period,
        model_route_id=policy.model_route_id,
        limit_value=policy.limit_value,
        action=policy.action,
        warn_threshold_pct=policy.warn_threshold_pct,
        critical_threshold_pct=policy.critical_threshold_pct,
        enabled=policy.enabled,
        description=policy.description,
        created_by=policy.created_by,
        used_value=used,
        reserved_value=reserved,
        remaining_value=remaining,
        utilization_pct=compute_utilization(policy.limit_value, used, reserved),
        period_key=pkey,
        enforcement_mode=_enforcement_mode(policy),
        created_at=policy.created_at,
        updated_at=policy.updated_at,
    )


def _organization_resource(policy: QuotaPolicy) -> bool:
    return (
        policy.resource_type != QuotaResourceEnum.TOKENS.value
        and policy.scope_type == QuotaScopeEnum.ORGANIZATION.value
        and not policy.model_route_id
        and policy.owner_principal_id in (None, policy.scope_id)
    )


async def _load_counters(
    session, policies: List[QuotaPolicy]
) -> dict[tuple[int, str], QuotaUsageCounter]:
    """Token counters accumulate over time. GPU inventory is a live gauge.

    Never persist a gauge or treat a stale counter as the available quantity.
    Read all relevant scopes in batches even when the summary spans many pages.
    """
    ids = [p.id for p in policies if p.resource_type == QuotaResourceEnum.TOKENS.value]
    counters = {}
    if ids:
        periods = {current_period_key(p.period) for p in policies}
        rows = (
            await session.exec(
                select(QuotaUsageCounter).where(
                    QuotaUsageCounter.policy_id.in_(ids),
                    QuotaUsageCounter.period_key.in_(periods),
                    QuotaUsageCounter.deleted_at.is_(None),
                )
            )
        ).all()
        counters = {(r.policy_id, r.period_key): r for r in rows}

    gauges = [p for p in policies if _organization_resource(p)]
    instances = QuotaResourceEnum.GPU_INSTANCES.value
    allocated = await org_model_allocations(
        session, {p.scope_id for p in gauges if p.resource_type != instances}
    )
    provisioned = await org_instance_counts(
        session, {p.scope_id for p in gauges if p.resource_type == instances}
    )
    for policy in gauges:
        scope = policy.scope_id
        slots, memory = allocated.get(scope, (0, 0))
        used = {
            QuotaResourceEnum.GPU_COUNT.value: slots,
            QuotaResourceEnum.GPU_MEMORY_MIB.value: memory,
            instances: provisioned.get(scope, 0),
        }[policy.resource_type]
        key = current_period_key(policy.period)
        counters[policy.id, key] = QuotaUsageCounter(
            policy_id=policy.id, period_key=key, used_value=used, reserved_value=0
        )
    return counters


@router.get("", response_model=QuotaPoliciesPublic)
async def list_quotas(
    session: SessionDep,
    ctx: TenantContextDep,
    page: int = _PAGE_QUERY,
    perPage: int = _PER_PAGE_QUERY,
    scope_type: Optional[str] = None,
    scope_id: Optional[DatabaseId] = None,
    resource_type: Optional[str] = None,
) -> QuotaPoliciesPublic:
    tenant_scope = policy_scope(ctx)
    stmt = select(QuotaPolicy).where(QuotaPolicy.deleted_at.is_(None))
    if tenant_scope is not None:
        stmt = stmt.where(QuotaPolicy.owner_principal_id == tenant_scope)
    if scope_type:
        stmt = stmt.where(QuotaPolicy.scope_type == scope_type)
    if scope_id is not None:
        stmt = stmt.where(QuotaPolicy.scope_id == scope_id)
    if resource_type:
        stmt = stmt.where(QuotaPolicy.resource_type == resource_type)

    total = int(
        (await session.exec(select(func.count()).select_from(stmt.subquery()))).one()
        or 0
    )
    rows = (
        await session.exec(
            stmt.order_by(QuotaPolicy.id.desc())
            .offset((page - 1) * perPage)
            .limit(perPage)
        )
    ).all()
    counters = await _load_counters(session, rows)
    items = [
        _to_public(r, counters.get((r.id, current_period_key(r.period)))) for r in rows
    ]
    return QuotaPoliciesPublic(
        items=items,
        pagination=Pagination(
            page=page,
            perPage=perPage,
            total=total,
            totalPage=(total + perPage - 1) // perPage if total else 0,
        ),
    )


@router.get("/status", response_model=QuotaStatusResponse)
async def get_quota_status(
    session: SessionDep,
    ctx: TenantContextDep,
    scope_type: Optional[str] = None,
    scope_id: Optional[DatabaseId] = None,
) -> QuotaStatusResponse:
    tenant_scope = policy_scope(ctx)
    stmt = select(QuotaPolicy).where(
        QuotaPolicy.deleted_at.is_(None),
        QuotaPolicy.enabled.is_(True),
    )
    if tenant_scope is not None:
        stmt = stmt.where(QuotaPolicy.owner_principal_id == tenant_scope)
    if scope_type:
        stmt = stmt.where(QuotaPolicy.scope_type == scope_type)
    if scope_id is not None:
        stmt = stmt.where(QuotaPolicy.scope_id == scope_id)
    rows = (await session.exec(stmt)).all()
    counters = await _load_counters(session, rows)
    items: List[QuotaStatusItem] = []
    for policy in rows:
        pkey = current_period_key(policy.period)
        counter = counters.get((policy.id, pkey))
        used = counter.used_value if counter else 0
        reserved = counter.reserved_value if counter else 0
        remaining = max(0, policy.limit_value - (used + reserved))
        mode = _enforcement_mode(policy)
        items.append(
            QuotaStatusItem(
                policy_id=policy.id,
                scope_type=policy.scope_type,
                scope_id=policy.scope_id,
                resource_type=policy.resource_type,
                period=policy.period,
                model_route_id=policy.model_route_id,
                period_key=pkey,
                warn_threshold_pct=policy.warn_threshold_pct,
                critical_threshold_pct=policy.critical_threshold_pct,
                limit_value=policy.limit_value,
                used_value=used,
                reserved_value=reserved,
                remaining_value=remaining,
                utilization_pct=compute_utilization(policy.limit_value, used, reserved),
                action=policy.action,
                enforcement_mode=mode,
                max_overshoot_note=(
                    MAX_OVERSHOOT_NOTE if mode == "eventual_consistent" else None
                ),
            )
        )
    return QuotaStatusResponse(items=items)


@router.post("", response_model=QuotaPolicyPublic, status_code=201)
async def create_quota(
    payload: QuotaPolicyCreate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> QuotaPolicyPublic:
    owner_org = policy_owner(ctx, payload)
    await validate_subject(session, ctx, payload, owner_org)
    route_id = payload.model_route_id or 0
    if payload.resource_type != QuotaResourceEnum.TOKENS and (
        payload.scope_type != QuotaScopeEnum.ORGANIZATION or route_id
    ):
        raise InvalidException(message="Live GPU quotas require an organization scope")
    if (
        payload.resource_type == QuotaResourceEnum.GPU_MEMORY_MIB
        and payload.action.value == "block"
    ):
        raise InvalidException(message="GPU memory usage supports monitoring only")
    with ManagementAudit(ctx, "quota.create", request) as audit:
        audit.bind_tenant(owner_org)
        dup = (
            await session.exec(
                select(QuotaPolicy).where(
                    QuotaPolicy.scope_type == payload.scope_type.value,
                    QuotaPolicy.scope_id == payload.scope_id,
                    QuotaPolicy.resource_type == payload.resource_type.value,
                    QuotaPolicy.period == payload.period.value,
                    QuotaPolicy.model_route_id == route_id,
                )
            )
        ).first()
        if dup is not None and dup.deleted_at is None:
            raise ConflictException(
                message="Quota policy already exists for this scope and resource"
            )
        await validate_hierarchy_bounds(
            session,
            scope_type=payload.scope_type.value,
            scope_id=payload.scope_id,
            owner_principal_id=owner_org,
            resource_type=payload.resource_type.value,
            period=payload.period.value,
            model_route_id=route_id,
            limit_value=payload.limit_value,
            exclude_policy_id=dup.id if dup is not None else None,
        )
        if dup is not None:
            policy = dup
            policy.deleted_at = None
            policy.owner_principal_id = owner_org
            policy.limit_value = payload.limit_value
            policy.action = payload.action.value
            policy.warn_threshold_pct = payload.warn_threshold_pct
            policy.critical_threshold_pct = payload.critical_threshold_pct
            policy.enabled = payload.enabled
            policy.description = payload.description
            policy.created_by = getattr(ctx.user, "id", None)
            await reset_policy_counter(session, policy)
        else:
            policy = QuotaPolicy(
                owner_principal_id=owner_org,
                scope_type=payload.scope_type.value,
                scope_id=payload.scope_id,
                resource_type=payload.resource_type.value,
                period=payload.period.value,
                model_route_id=route_id,
                limit_value=payload.limit_value,
                action=payload.action.value,
                warn_threshold_pct=payload.warn_threshold_pct,
                critical_threshold_pct=payload.critical_threshold_pct,
                enabled=payload.enabled,
                description=payload.description,
                created_by=getattr(ctx.user, "id", None),
            )
        session.add(policy)
        await session.commit()
        await session.refresh(policy)
        await broadcast_quota_invalidation()
        await refresh_quota_cache(session)
        audit.record("created", resource=policy)
        counters = await _load_counters(session, [policy])
        return _to_public(
            policy, counters.get((policy.id, current_period_key(policy.period)))
        )


@router.put("/{policy_id}", response_model=QuotaPolicyPublic)
async def update_quota(
    policy_id: int,
    payload: QuotaPolicyUpdate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> QuotaPolicyPublic:
    policy_scope(ctx)
    with ManagementAudit(ctx, "quota.update", request) as audit:
        policy = await session.get(QuotaPolicy, policy_id)
        if policy is None or policy.deleted_at is not None:
            raise NotFoundException(message=f"Quota policy {policy_id} not found")
        ensure_writable(ctx, policy)
        audit.bind_tenant(policy.owner_principal_id)
        new_limit = (
            payload.limit_value
            if payload.limit_value is not None
            else policy.limit_value
        )
        effective_enabled = (
            payload.enabled if payload.enabled is not None else policy.enabled
        )
        if effective_enabled and (
            payload.limit_value is not None or payload.enabled is True
        ):
            await validate_hierarchy_bounds(
                session,
                scope_type=policy.scope_type,
                scope_id=policy.scope_id,
                owner_principal_id=policy.owner_principal_id,
                resource_type=policy.resource_type,
                period=policy.period,
                model_route_id=policy.model_route_id,
                limit_value=new_limit,
                exclude_policy_id=policy.id,
            )
        if payload.limit_value is not None:
            policy.limit_value = new_limit
        if payload.action is not None:
            if (
                policy.resource_type == QuotaResourceEnum.GPU_MEMORY_MIB.value
                and payload.action.value == "block"
                and policy.action != "block"
            ):
                raise InvalidException(
                    message="GPU memory usage supports monitoring only"
                )
            policy.action = payload.action.value
        if payload.warn_threshold_pct is not None:
            policy.warn_threshold_pct = payload.warn_threshold_pct
        if payload.critical_threshold_pct is not None:
            policy.critical_threshold_pct = payload.critical_threshold_pct
        if policy.warn_threshold_pct > policy.critical_threshold_pct:
            raise InvalidException(
                message="warn_threshold_pct must be <= critical_threshold_pct"
            )
        if payload.enabled is not None:
            policy.enabled = payload.enabled
        if payload.description is not None:
            policy.description = payload.description
        session.add(policy)
        await session.commit()
        await session.refresh(policy)
        await broadcast_quota_invalidation()
        await refresh_quota_cache(session)
        audit.record("updated", resource=policy)
        counters = await _load_counters(session, [policy])
        return _to_public(
            policy, counters.get((policy.id, current_period_key(policy.period)))
        )


@router.delete("/{policy_id}", status_code=204)
async def delete_quota(
    policy_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> None:
    policy_scope(ctx)
    with ManagementAudit(ctx, "quota.delete", request) as audit:
        policy = await session.get(QuotaPolicy, policy_id)
        if policy is None or policy.deleted_at is not None:
            raise NotFoundException(message=f"Quota policy {policy_id} not found")
        ensure_writable(ctx, policy)
        audit.bind_tenant(policy.owner_principal_id)
        from datetime import datetime, timezone

        policy.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(policy)
        await session.commit()
        await broadcast_quota_invalidation()
        await refresh_quota_cache(session)
        audit.record("deleted", resource=policy)


@router.post("/{policy_id}/reset", response_model=QuotaPolicyPublic)
async def reset_quota(
    policy_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> QuotaPolicyPublic:
    policy_scope(ctx)
    with ManagementAudit(ctx, "quota.reset", request) as audit:
        policy = await session.get(QuotaPolicy, policy_id)
        if policy is None or policy.deleted_at is not None:
            raise NotFoundException(message=f"Quota policy {policy_id} not found")
        ensure_writable(ctx, policy)
        audit.bind_tenant(policy.owner_principal_id)
        if policy.resource_type != QuotaResourceEnum.TOKENS.value:
            raise InvalidException(message="Live GPU inventory cannot be reset")
        counter = await reset_policy_counter(session, policy)
        await session.commit()
        audit.record("reset", resource=policy)
        return _to_public(policy, counter)
