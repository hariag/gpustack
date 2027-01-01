"""Organization-bound subscription management and isolated billing previews."""

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import select

from tokenflash.api.exceptions import (
    ConflictException,
    ForbiddenException,
    InvalidException,
    NotFoundException,
)
from tokenflash.api.management_audit import ManagementAudit
from tokenflash.schemas.billing import BillingLineItem, BillingInvoice, BillingPlan
from tokenflash.schemas.billing_contracts import (
    PlanCreate,
    PlanPublic,
    PlanEnd,
    TrialRequest,
    TrialResult,
)
from tokenflash.schemas.clusters import Cluster
from tokenflash.schemas.gpu_instance_types import GPUInstanceType
from tokenflash.schemas.metered_usage import MeteredUsage, METER_STORAGE_CAPACITY
from tokenflash.schemas.models import Model
from tokenflash.schemas.principals import Principal, PrincipalType, OrgRole
from tokenflash.server.billing_pricing import current_month, preview_charges
from tokenflash.server.billing_engine import _billing_period_bounds
from tokenflash.server.billing_settlement import RatingBatch
from tokenflash.server.deps import PlatformAdminDep, SessionDep, TenantContextDep

router = APIRouter()


class PriceTarget(BaseModel):
    kind: str
    key: str
    name: str


@router.get("/targets", response_model=list[PriceTarget])
async def list_targets(
    session: SessionDep, admin: PlatformAdminDep
) -> list[PriceTarget]:
    """Suggest actual meter keys to admins without exposing a fleet-wide catalog to members."""
    scope = admin.current_principal_id
    models = select(Model.name).where(Model.deleted_at.is_(None))
    types = (
        select(GPUInstanceType.name, GPUInstanceType.snapshot, Cluster.name)
        .join(Cluster, Cluster.id == GPUInstanceType.cluster_id)
        .where(Cluster.deleted_at.is_(None), GPUInstanceType.deleted_at.is_(None))
    )
    storage = select(MeteredUsage.sku).where(
        MeteredUsage.meter_key == METER_STORAGE_CAPACITY,
        MeteredUsage.deleted_at.is_(None),
        MeteredUsage.sku.is_not(None),
    )
    if scope is not None:
        models = models.where(Model.owner_principal_id == scope)
        types = types.where(Cluster.owner_principal_id == scope)
        storage = storage.where(
            func.coalesce(
                MeteredUsage.consumer_principal_id, MeteredUsage.owner_principal_id
            )
            == scope
        )
    result = []
    for kind, stmt, col in (
        ("model", models, Model.name),
        ("storage", storage, MeteredUsage.sku),
    ):
        keys = (await session.exec(stmt.distinct().order_by(col).limit(1000))).all()
        result.extend(PriceTarget(kind=kind, key=key, name=key) for key in keys if key)
    for name, key, cluster in (
        await session.exec(types.order_by(GPUInstanceType.name).limit(1000))
    ).all():
        result.append(PriceTarget(kind="compute", key=key, name=f"{name} · {cluster}"))
    return result


def require_scope(ctx, owner):
    if not ctx.is_platform_admin or ctx.current_principal_id not in (None, owner):
        raise ForbiddenException(
            message="Select the matching organization or all organizations"
        )


async def lock_org(session, org_id):
    org = (
        await session.exec(
            select(Principal)
            .where(
                Principal.id == org_id,
                Principal.kind == PrincipalType.ORG,
                Principal.is_active.is_(True),
                Principal.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).first()
    if org is None:
        raise NotFoundException(message="Active organization not found")


@router.post("/preview", response_model=TrialResult)
async def estimate_contract(
    payload: TrialRequest, ctx: TenantContextDep
) -> TrialResult:
    """Read no usage and create no financial entry. All numbers come from the form."""
    if (
        not getattr(ctx.user, "id", None)
        or getattr(ctx.user, "kind", None) != PrincipalType.USER
    ):
        raise ForbiddenException(message="Sign in to preview charges")
    try:
        return preview_charges(payload)
    except (ArithmeticError, ValueError) as exc:
        raise InvalidException(
            message="The quoted amount is outside the supported range"
        ) from exc


async def _public(session, plan):
    month = current_month()
    start, end = _billing_period_bounds(month)
    used = (
        await session.exec(
            select(
                BillingLineItem.plan_item, func.sum(BillingLineItem.included_quantity)
            )
            .where(
                BillingLineItem.owner_principal_id == plan.owner_principal_id,
                BillingLineItem.plan_id == plan.id,
                BillingLineItem.plan_item.is_not(None),
                BillingLineItem.deleted_at.is_(None),
                BillingLineItem.billing_date >= start,
                BillingLineItem.billing_date < end,
            )
            .group_by(BillingLineItem.plan_item)
        )
    ).all()
    base = PlanPublic.model_validate(plan, from_attributes=True)
    included = dict(used)
    base.used_units = [
        Decimal(included.get(index, 0)) / term.unit_scale
        for index, term in enumerate(base.items)
    ]
    base.current_month = month
    return base


@router.get("/plans", response_model=list[PlanPublic])
async def list_plans(session: SessionDep, ctx: TenantContextDep) -> list[PlanPublic]:
    owner = ctx.current_principal_id
    if not ctx.is_platform_admin and (
        owner is None
        or ctx.org_role != OrgRole.OWNER
        or getattr(ctx, "current_is_personal_scope", False)
    ):
        raise ForbiddenException(
            message="Only organization managers can view subscriptions"
        )
    stmt = select(BillingPlan).where(BillingPlan.deleted_at.is_(None))
    if owner is not None:
        stmt = stmt.where(BillingPlan.owner_principal_id == owner)
    if not ctx.is_platform_admin:
        stmt = stmt.where(BillingPlan.enabled.is_(True))
    rows = (await session.exec(stmt.order_by(BillingPlan.id.desc()))).all()
    return [await _public(session, p) for p in rows]


async def _check_period(session, plan):
    if plan.first_month < current_month():
        raise InvalidException(message="Subscriptions cannot start in a past month")
    overlap = (
        await session.exec(
            select(BillingPlan.id)
            .where(
                BillingPlan.deleted_at.is_(None),
                BillingPlan.enabled.is_(True),
                BillingPlan.owner_principal_id == plan.owner_principal_id,
                BillingPlan.first_month <= (plan.last_month or "2099-12"),
                BillingPlan.last_month.is_(None)
                | (BillingPlan.last_month >= plan.first_month),
            )
            .limit(1)
        )
    ).first()
    if overlap is not None:
        raise ConflictException(
            message="This organization already has a subscription for that month"
        )
    start, _ = _billing_period_bounds(plan.first_month)
    settled = (
        await session.exec(
            select(BillingLineItem.id)
            .where(
                BillingLineItem.owner_principal_id == plan.owner_principal_id,
                BillingLineItem.deleted_at.is_(None),
                BillingLineItem.billing_date >= start,
            )
            .limit(1)
        )
    ).first()
    invoiced = (
        await session.exec(
            select(BillingInvoice.id)
            .where(
                BillingInvoice.owner_principal_id == plan.owner_principal_id,
                BillingInvoice.deleted_at.is_(None),
                BillingInvoice.billing_period >= plan.first_month,
                BillingInvoice.status == "issued",
            )
            .limit(1)
        )
    ).first()
    if settled is not None or invoiced is not None:
        raise ConflictException(
            message="Charges exist for this month. Choose a future month."
        )


async def _start_plan(session, plan):
    """Post the first monthly fee only when the contract starts this month."""
    if not plan.enabled or plan.first_month != current_month():
        return
    await session.flush()
    batch = await RatingBatch.load(session, rates=[])
    batch.plans = {plan.id: plan}
    await batch.monthly_fees(plan.first_month)
    await batch.finish()


@router.post("/plans", response_model=PlanPublic, status_code=201)
async def enroll_plan(
    payload: PlanCreate,
    session: SessionDep,
    ctx: TenantContextDep,
    admin: PlatformAdminDep,
    request: Request,
) -> PlanPublic:
    owner = payload.owner_principal_id
    require_scope(ctx, owner)
    with ManagementAudit(ctx, "billing_plan.create", request) as audit:
        audit.bind_tenant(owner)
        await lock_org(session, owner)
        if payload.enabled:
            await _check_period(session, payload)
        plan = BillingPlan(
            **payload.model_dump(exclude={"items"}),
            created_by=ctx.user.id,
            items=[it.model_dump(mode="json") for it in payload.items],
        )
        session.add(plan)
        await _start_plan(session, plan)
        await session.commit()
        await session.refresh(plan)
        audit.record("created", resource=plan)
        return await _public(session, plan)


async def _lock_plan(session, ctx, plan_id):
    plan = (
        await session.exec(
            select(BillingPlan)
            .where(BillingPlan.id == plan_id, BillingPlan.deleted_at.is_(None))
            .with_for_update()
        )
    ).first()
    if not plan:
        raise NotFoundException(message="Subscription not found")
    require_scope(ctx, plan.owner_principal_id)
    return plan


@router.post("/plans/{plan_id}/activate", response_model=PlanPublic)
async def activate_plan(
    plan_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    admin: PlatformAdminDep,
    request: Request,
) -> PlanPublic:
    with ManagementAudit(ctx, "billing_plan.activate", request) as audit:
        plan = await _lock_plan(session, ctx, plan_id)
        audit.bind_tenant(plan.owner_principal_id)
        if plan.enabled:
            raise ConflictException(
                message="This subscription has already been activated"
            )
        await lock_org(session, plan.owner_principal_id)
        await _check_period(session, plan)
        plan.enabled = True
        session.add(plan)
        await _start_plan(session, plan)
        await session.commit()
        await session.refresh(plan)
        audit.record("activated", resource=plan)
        return await _public(session, plan)


@router.put("/plans/{plan_id}/end", response_model=PlanPublic)
async def end_plan(
    plan_id: int,
    payload: PlanEnd,
    session: SessionDep,
    ctx: TenantContextDep,
    admin: PlatformAdminDep,
    request: Request,
) -> PlanPublic:
    with ManagementAudit(ctx, "billing_plan.end", request) as audit:
        plan = await _lock_plan(session, ctx, plan_id)
        if not plan.enabled or payload.last_month < max(
            current_month(), plan.first_month
        ):
            raise InvalidException(
                message="The last month cannot precede the current or first month"
            )
        if plan.last_month and payload.last_month > plan.last_month:
            raise ConflictException(message="Use a new contract to extend the term")
        audit.bind_tenant(plan.owner_principal_id)
        plan.last_month = payload.last_month
        session.add(plan)
        await session.commit()
        await session.refresh(plan)
        audit.record("updated", resource=plan)
        return await _public(session, plan)


@router.delete("/plans/{plan_id}", status_code=204)
async def remove_plan(
    plan_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    admin: PlatformAdminDep,
    request: Request,
) -> None:
    with ManagementAudit(ctx, "billing_plan.delete", request) as audit:
        plan = await _lock_plan(session, ctx, plan_id)
        if plan.enabled and plan.first_month <= current_month():
            raise ConflictException(
                message="An active contract must end at a month boundary"
            )
        audit.bind_tenant(plan.owner_principal_id)
        plan.deleted_at = datetime.now(timezone.utc)
        session.add(plan)
        await session.commit()
        audit.record("deleted", resource=plan)
