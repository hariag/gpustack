"""Billing rates, cost centers, budgets, summary, breakdown, and invoice APIs."""

import io
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field as PydanticField
from sqlalchemy import func, update
from sqlmodel import select

from collections import defaultdict

from tokenflash.api.exceptions import (
    ConflictException,
    ForbiddenException,
    InvalidException,
    NotFoundException,
)
from tokenflash.api.management_audit import ManagementAudit
from tokenflash.schemas.billing import (
    BillingBudget,
    BillingBudgetCreate,
    BillingBudgetPublic,
    BillingBudgetUpdate,
    BillingInvoice,
    BillingInvoicePublic,
    BillingInvoicesPublic,
    BillingLineItem,
    BillingLineItemPublic,
    BillingLineItemsPublic,
    BillingReportPublic,
    BillingReportRow,
    BillingSummaryPublic,
    CostCenter,
    CostCenterAssignment,
    CostCenterAssignmentCreate,
    CostCenterAssignmentPublic,
    CostCenterCreate,
    CostCenterPublic,
    CostCenterUpdate,
    InvoiceStatusEnum,
    PricingRate,
    PricingRateCreate,
    PricingRatePublic,
    PricingRateUpdate,
    PricingScopeEnum,
)
from tokenflash.schemas.common import DatabaseId, Pagination
from tokenflash.schemas.principals import OrgRole
from tokenflash.schemas.tariff import Currency, Month
from tokenflash.schemas.billing_contracts import family, market
from tokenflash.routes.billing_contracts import (
    router as contracts_router,
    require_scope,
    lock_org,
)
from tokenflash.routes.billing_compute import router as compute_router
from tokenflash.routes.billing_fx import router as fx_router
from tokenflash.server.billing_fx import FX_COLUMNS, export_values, total_value
from tokenflash.server.billing_pricing import (
    BILLING_TZ,
    current_month,
    utc,
    select_price,
)
from tokenflash.server.billing_engine import (
    _billing_period_bounds,
    broadcast_pricing_invalidation,
    generate_monthly_invoice,
    resolve_effective_rate,
)
from tokenflash.server.deps import PlatformAdminDep, SessionDep, TenantContextDep
from tokenflash.utils.tabular_export import _encode_csv_rows

router = APIRouter()
router.include_router(contracts_router)
router.include_router(fx_router)
router.include_router(compute_router)

_PAGE_QUERY = Query(default=1, ge=1)
_PER_PAGE_QUERY = Query(default=50, ge=1, le=200)
ExportFmt = Literal["csv", "xlsx"]


class BillingExportRequest(BaseModel):
    format: ExportFmt = "csv"
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    meter_type: Optional[str] = None
    owner_principal_id: Optional[int] = None


class GenerateInvoiceRequest(BaseModel):
    owner_principal_id: int = PydanticField(gt=0)
    billing_period: Month
    currency: Currency = "CNY"


def _billing_scope(ctx) -> tuple[Optional[int], Optional[int]]:
    """Return ``(org_scope, user_scope)`` for billing reads."""
    if ctx.is_platform_admin:
        return ctx.current_principal_id, None
    if ctx.org_role == OrgRole.OWNER and ctx.current_principal_id is not None:
        return ctx.current_principal_id, None
    if not getattr(ctx.user, "id", None):
        raise ForbiddenException(message="A billing principal is required")
    return ctx.current_principal_id or ctx.user.id, ctx.user.id


def _require_org_manager(ctx) -> Optional[int]:
    if getattr(ctx, "current_is_personal_scope", False):
        raise ForbiddenException(message="Choose an organization to manage billing")
    if ctx.is_platform_admin:
        return ctx.current_principal_id
    if ctx.org_role == OrgRole.OWNER and ctx.current_principal_id is not None:
        return ctx.current_principal_id
    raise ForbiddenException(
        message="This billing action requires platform admin or organization owner"
    )


def _rate_public(r: PricingRate) -> PricingRatePublic:
    return PricingRatePublic(
        id=r.id,
        owner_principal_id=r.owner_principal_id,
        scope_type=r.scope_type,
        scope_id=r.scope_id,
        meter_type=r.meter_type,
        target_key=r.target_key,
        unit_scale=Decimal(str(r.unit_scale)),
        unit_price=Decimal(str(r.unit_price)),
        currency=r.currency,
        effective_from=r.effective_from,
        effective_to=r.effective_to,
        peak=r.peak,
        enabled=r.enabled,
    )


def _line_public(item: BillingLineItem) -> BillingLineItemPublic:
    return BillingLineItemPublic(
        id=item.id,
        source_table=item.source_table,
        source_key=item.source_key,
        meter_type=item.meter_type,
        billing_date=item.billing_date,
        owner_principal_id=item.owner_principal_id,
        user_id=item.user_id,
        api_key_id=item.api_key_id,
        cost_center_id=item.cost_center_id,
        target_key=item.target_key,
        resource_name=item.resource_name,
        raw_quantity=Decimal(str(item.raw_quantity)),
        unit_scale=Decimal(str(item.unit_scale)),
        unit_price=Decimal(str(item.unit_price)),
        amount=Decimal(str(item.amount)),
        currency=item.currency,
        rate_id=item.rate_id,
        measured_at=item.measured_at,
        included_quantity=item.included_quantity,
        time_band=item.time_band,
        plan_id=item.plan_id,
        invoice_id=item.invoice_id,
        frozen=item.frozen,
        fx_snapshot=item.fx_snapshot,
        settled_at=item.created_at,
    )


def _invoice_public(inv: BillingInvoice) -> BillingInvoicePublic:
    return BillingInvoicePublic(
        id=inv.id,
        owner_principal_id=inv.owner_principal_id,
        billing_period=inv.billing_period,
        status=inv.status,
        currency=inv.currency,
        total_amount=Decimal(str(inv.total_amount)),
        line_item_count=inv.line_item_count,
        breakdown=inv.breakdown,
        fx_snapshot=inv.fx_snapshot,
        issued_at=inv.issued_at,
    )


def _apply_line_filters(
    stmt,
    *,
    org_scope: Optional[int],
    user_scope: Optional[int],
    start_date: Optional[date],
    end_date: Optional[date],
    meter_type: Optional[str],
    owner_principal_id: Optional[int],
):
    if org_scope is not None:
        stmt = stmt.where(BillingLineItem.owner_principal_id == org_scope)
    elif owner_principal_id is not None:
        stmt = stmt.where(BillingLineItem.owner_principal_id == owner_principal_id)
    if user_scope is not None:
        stmt = stmt.where(BillingLineItem.user_id == user_scope)
    if start_date is not None:
        stmt = stmt.where(BillingLineItem.billing_date >= start_date)
    if end_date is not None:
        stmt = stmt.where(BillingLineItem.billing_date <= end_date)
    if meter_type:
        stmt = stmt.where(BillingLineItem.meter_type == meter_type)
    return stmt


def _export_tabular_response(
    fmt: ExportFmt, filename: str, headers: List[str], rows: List[List[object]]
) -> Response:
    if fmt == "xlsx":
        import xlsxwriter

        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True, "constant_memory": True})
        ws = wb.add_worksheet("billing")
        ws.write_row(0, 0, headers)
        for idx, row in enumerate(rows, start=1):
            for col_idx, val in enumerate(row):
                ws.write_string(idx, col_idx, "" if val is None else str(val))
        wb.close()
        return Response(
            content=buf.getvalue(),
            media_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
            headers={"Content-Disposition": f'attachment; filename="{filename}.xlsx"'},
        )
    encoded = b"\xef\xbb\xbf" + _encode_csv_rows([headers, *rows])
    return StreamingResponse(
        iter([encoded]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}.csv"'},
    )


# ---------------------------------------------------------------------------
# Pricing Rates
# ---------------------------------------------------------------------------


@router.get("/rates", response_model=List[PricingRatePublic])
async def list_pricing_rates(
    session: SessionDep,
    ctx: TenantContextDep,
    meter_type: Optional[str] = None,
) -> List[PricingRatePublic]:
    stmt = select(PricingRate).where(PricingRate.deleted_at.is_(None))
    if ctx.current_principal_id is not None:
        stmt = stmt.where(
            (PricingRate.scope_type == PricingScopeEnum.PLATFORM.value)
            | (PricingRate.scope_id == ctx.current_principal_id)
        )
    elif not ctx.is_platform_admin:
        stmt = stmt.where(PricingRate.scope_type == PricingScopeEnum.PLATFORM.value)
    if not ctx.is_platform_admin:
        stmt = stmt.where(PricingRate.enabled.is_(True))
    if meter_type:
        stmt = stmt.where(PricingRate.meter_type == meter_type)
    rows = (await session.exec(stmt.order_by(PricingRate.id.desc()))).all()
    return [_rate_public(r) for r in rows]


@router.get("/rates/effective", response_model=Optional[PricingRatePublic])
async def get_effective_rate(
    session: SessionDep,
    ctx: TenantContextDep,
    meter_type: str,
    target_key: str = "*",
    at_time: Optional[datetime] = None,
) -> Optional[PricingRatePublic]:
    rates = (
        await session.exec(
            select(PricingRate).where(
                PricingRate.deleted_at.is_(None),
                PricingRate.enabled.is_(True),
            )
        )
    ).all()
    selected = resolve_effective_rate(
        rates,
        meter_type=meter_type,
        target_key=target_key,
        at_time=at_time or datetime.now(timezone.utc),
        org_id=ctx.current_principal_id,
    )
    if selected is None:
        return None
    result = _rate_public(selected)
    _, result.unit_price = select_price(
        selected.unit_price, selected.peak, at_time or datetime.now(timezone.utc)
    )
    return result


async def _validate_rate_mode(session, rate: PricingRate) -> None:
    if rate.effective_to is not None and utc(rate.effective_to) <= utc(
        rate.effective_from
    ):
        raise InvalidException(
            message="The end of the price window must follow the start"
        )
    if not rate.enabled:
        return
    stmt = select(PricingRate).where(
        PricingRate.deleted_at.is_(None),
        PricingRate.enabled.is_(True),
        PricingRate.scope_type == rate.scope_type,
        PricingRate.scope_id == rate.scope_id,
        PricingRate.target_key == rate.target_key,
        PricingRate.effective_to.is_(None)
        | (PricingRate.effective_to > rate.effective_from),
    )
    if rate.effective_to:
        stmt = stmt.where(PricingRate.effective_from < rate.effective_to)
    if rate.id is not None:
        stmt = stmt.where(PricingRate.id != rate.id)
    for other in (await session.exec(stmt.with_for_update())).all():
        if market(other.meter_type) != market(rate.meter_type):
            continue
        if family(other.meter_type) != family(rate.meter_type):
            raise ConflictException(
                message="This target has a conflicting charging mode"
            )
        if other.meter_type == rate.meter_type and utc(other.effective_from) == utc(
            rate.effective_from
        ):
            raise ConflictException(message="A price already starts at that time")


@router.post("/rates", response_model=PricingRatePublic, status_code=201)
async def create_pricing_rate(
    payload: PricingRateCreate,
    session: SessionDep,
    admin: PlatformAdminDep,
    ctx: TenantContextDep,
    request: Request,
) -> PricingRatePublic:
    owner_org = (
        payload.scope_id
        if payload.scope_type == PricingScopeEnum.ORGANIZATION
        else None
    )
    with ManagementAudit(ctx, "billing_rate.create", request) as audit:
        audit.bind_tenant(owner_org)
        require_scope(ctx, owner_org)
        if owner_org is not None:
            await lock_org(session, owner_org)
        rate = PricingRate(
            owner_principal_id=owner_org,
            scope_type=payload.scope_type.value,
            scope_id=(
                payload.scope_id
                if payload.scope_type == PricingScopeEnum.ORGANIZATION
                else 0
            ),
            meter_type=payload.meter_type.value,
            target_key=payload.target_key,
            unit_scale=payload.unit_scale,
            unit_price=payload.unit_price,
            currency=payload.currency,
            effective_from=utc(payload.effective_from),
            effective_to=utc(payload.effective_to) if payload.effective_to else None,
            peak=payload.peak.model_dump(mode="json") if payload.peak else None,
            enabled=payload.enabled,
            created_by=ctx.user.id,
        )
        await _validate_rate_mode(session, rate)
        session.add(rate)
        await session.commit()
        await session.refresh(rate)
        await broadcast_pricing_invalidation()
        audit.record("created", resource=rate)
        return _rate_public(rate)


@router.put("/rates/{rate_id}", response_model=PricingRatePublic)
async def update_pricing_rate(
    rate_id: int,
    payload: PricingRateUpdate,
    session: SessionDep,
    admin: PlatformAdminDep,
    ctx: TenantContextDep,
    request: Request,
) -> PricingRatePublic:
    with ManagementAudit(ctx, "billing_rate.update", request) as audit:
        rate = await session.get(PricingRate, rate_id)
        if rate is None or rate.deleted_at is not None:
            raise NotFoundException(message=f"Pricing rate {rate_id} not found")
        require_scope(ctx, rate.owner_principal_id)
        audit.bind_tenant(rate.owner_principal_id)
        if payload.unit_scale is not None:
            rate.unit_scale = payload.unit_scale
        if payload.unit_price is not None:
            rate.unit_price = payload.unit_price
        if "effective_to" in payload.model_fields_set:
            rate.effective_to = (
                utc(payload.effective_to) if payload.effective_to else None
            )
        if "peak" in payload.model_fields_set:
            rate.peak = payload.peak.model_dump(mode="json") if payload.peak else None
        if payload.enabled is not None:
            rate.enabled = payload.enabled
        await _validate_rate_mode(session, rate)
        session.add(rate)
        await session.commit()
        await session.refresh(rate)
        await broadcast_pricing_invalidation()
        audit.record("updated", resource=rate)
        return _rate_public(rate)


@router.delete("/rates/{rate_id}", status_code=204)
async def delete_pricing_rate(
    rate_id: int,
    session: SessionDep,
    admin: PlatformAdminDep,
    ctx: TenantContextDep,
    request: Request,
) -> None:
    with ManagementAudit(ctx, "billing_rate.delete", request) as audit:
        rate = await session.get(PricingRate, rate_id)
        if rate is None or rate.deleted_at is not None:
            raise NotFoundException(message=f"Pricing rate {rate_id} not found")
        require_scope(ctx, rate.owner_principal_id)
        audit.bind_tenant(rate.owner_principal_id)
        rate.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(rate)
        await session.commit()
        await broadcast_pricing_invalidation()
        audit.record("deleted", resource=rate)


# ---------------------------------------------------------------------------
# Cost Centers
# ---------------------------------------------------------------------------


@router.get("/cost-centers", response_model=List[CostCenterPublic])
async def list_cost_centers(
    session: SessionDep,
    ctx: TenantContextDep,
) -> List[CostCenterPublic]:
    tenant_scope = _require_org_manager(ctx)
    stmt = select(CostCenter).where(CostCenter.deleted_at.is_(None))
    if tenant_scope is not None:
        stmt = stmt.where(CostCenter.owner_principal_id == tenant_scope)
    rows = (await session.exec(stmt.order_by(CostCenter.id.desc()))).all()
    return [
        CostCenterPublic(
            id=r.id,
            owner_principal_id=r.owner_principal_id,
            code=r.code,
            name=r.name,
            description=r.description,
            enabled=r.enabled,
        )
        for r in rows
    ]


@router.post("/cost-centers", response_model=CostCenterPublic, status_code=201)
async def create_cost_center(
    payload: CostCenterCreate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> CostCenterPublic:
    tenant_scope = _require_org_manager(ctx)
    owner_org = tenant_scope if tenant_scope is not None else payload.owner_principal_id
    with ManagementAudit(ctx, "cost_center.create", request) as audit:
        audit.bind_tenant(owner_org)
        dup = (
            await session.exec(
                select(CostCenter).where(
                    CostCenter.owner_principal_id == owner_org,
                    CostCenter.code == payload.code,
                )
            )
        ).first()
        if dup is not None and dup.deleted_at is None:
            raise ConflictException(
                message=f"Cost center with code '{payload.code}' already exists"
            )
        if dup is not None:
            cc = dup
            cc.deleted_at = None
            cc.name = payload.name
            cc.description = payload.description
            cc.enabled = payload.enabled
        else:
            cc = CostCenter(
                owner_principal_id=owner_org,
                code=payload.code,
                name=payload.name,
                description=payload.description,
                enabled=payload.enabled,
            )
        session.add(cc)
        await session.commit()
        await session.refresh(cc)
        audit.record("created", resource=cc)
        return CostCenterPublic(
            id=cc.id,
            owner_principal_id=cc.owner_principal_id,
            code=cc.code,
            name=cc.name,
            description=cc.description,
            enabled=cc.enabled,
        )


@router.put("/cost-centers/{cost_center_id}", response_model=CostCenterPublic)
async def update_cost_center(
    cost_center_id: int,
    payload: CostCenterUpdate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> CostCenterPublic:
    tenant_scope = _require_org_manager(ctx)
    with ManagementAudit(ctx, "cost_center.update", request) as audit:
        cc = await session.get(CostCenter, cost_center_id, with_for_update=True)
        if cc is None or cc.deleted_at is not None:
            raise NotFoundException(message=f"Cost center {cost_center_id} not found")
        if tenant_scope is not None and cc.owner_principal_id != tenant_scope:
            raise ForbiddenException(message="Not permitted to update cost center")
        audit.bind_tenant(cc.owner_principal_id)
        if payload.name is not None:
            cc.name = payload.name
        if payload.description is not None:
            cc.description = payload.description
        if payload.enabled is not None:
            cc.enabled = payload.enabled
        session.add(cc)
        await session.commit()
        await session.refresh(cc)
        audit.record("updated", resource=cc)
        return CostCenterPublic(
            id=cc.id,
            owner_principal_id=cc.owner_principal_id,
            code=cc.code,
            name=cc.name,
            description=cc.description,
            enabled=cc.enabled,
        )


@router.delete("/cost-centers/{cost_center_id}", status_code=204)
async def delete_cost_center(
    cost_center_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> None:
    tenant_scope = _require_org_manager(ctx)
    with ManagementAudit(ctx, "cost_center.delete", request) as audit:
        cc = await session.get(CostCenter, cost_center_id, with_for_update=True)
        if cc is None or cc.deleted_at is not None:
            raise NotFoundException(message=f"Cost center {cost_center_id} not found")
        if tenant_scope is not None and cc.owner_principal_id != tenant_scope:
            raise ForbiddenException(message="Not permitted to delete cost center")
        audit.bind_tenant(cc.owner_principal_id)
        linked = await session.exec(
            select(BillingBudget.id)
            .where(
                BillingBudget.cost_center_id == cc.id,
                BillingBudget.deleted_at.is_(None),
            )
            .limit(1)
        )
        if linked.first() is not None:
            raise ConflictException(
                message="Remove linked budgets before deleting this cost center"
            )
        cc.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
        # Reusing a center code must never silently reactivate old mappings.
        await session.exec(
            update(CostCenterAssignment)
            .where(
                CostCenterAssignment.cost_center_id == cc.id,
                CostCenterAssignment.deleted_at.is_(None),
            )
            .values(deleted_at=cc.deleted_at)
        )
        session.add(cc)
        await session.commit()
        audit.record("deleted", resource=cc)


@router.get(
    "/cost-centers/{cost_center_id}/assignments",
    response_model=List[CostCenterAssignmentPublic],
)
async def list_cost_center_assignments(
    cost_center_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
) -> List[CostCenterAssignmentPublic]:
    tenant_scope = _require_org_manager(ctx)
    cc = await session.get(CostCenter, cost_center_id)
    if cc is None or cc.deleted_at is not None:
        raise NotFoundException(message=f"Cost center {cost_center_id} not found")
    if tenant_scope is not None and cc.owner_principal_id != tenant_scope:
        raise ForbiddenException(message="Not permitted to view cost center")
    rows = (
        await session.exec(
            select(CostCenterAssignment).where(
                CostCenterAssignment.cost_center_id == cost_center_id,
                CostCenterAssignment.deleted_at.is_(None),
            )
        )
    ).all()
    return [
        CostCenterAssignmentPublic(
            id=r.id,
            owner_principal_id=r.owner_principal_id,
            cost_center_id=r.cost_center_id,
            scope_type=r.scope_type,
            target_ref=r.target_ref,
        )
        for r in rows
    ]


@router.post(
    "/cost-centers/{cost_center_id}/assignments",
    response_model=CostCenterAssignmentPublic,
    status_code=201,
)
async def create_cost_center_assignment(
    cost_center_id: int,
    payload: CostCenterAssignmentCreate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> CostCenterAssignmentPublic:
    tenant_scope = _require_org_manager(ctx)
    cc = await session.get(CostCenter, cost_center_id, with_for_update=True)
    if cc is None or cc.deleted_at is not None:
        raise NotFoundException(message=f"Cost center {cost_center_id} not found")
    if tenant_scope is not None and cc.owner_principal_id != tenant_scope:
        raise ForbiddenException(message="Not permitted to modify cost center")
    with ManagementAudit(ctx, "cost_center.assignment.create", request) as audit:
        audit.bind_tenant(cc.owner_principal_id)
        dup = (
            await session.exec(
                select(CostCenterAssignment).where(
                    CostCenterAssignment.owner_principal_id == cc.owner_principal_id,
                    CostCenterAssignment.scope_type == payload.scope_type.value,
                    CostCenterAssignment.target_ref == payload.target_ref,
                )
            )
        ).first()
        if dup is not None and dup.deleted_at is None:
            raise ConflictException(
                message="Cost center assignment already exists for this scope"
            )
        if dup is not None:
            row = dup
            row.deleted_at = None
            row.cost_center_id = cc.id
        else:
            row = CostCenterAssignment(
                owner_principal_id=cc.owner_principal_id,
                cost_center_id=cc.id,
                scope_type=payload.scope_type.value,
                target_ref=payload.target_ref,
            )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        audit.record("created", resource=row)
        return CostCenterAssignmentPublic(
            id=row.id,
            owner_principal_id=row.owner_principal_id,
            cost_center_id=row.cost_center_id,
            scope_type=row.scope_type,
            target_ref=row.target_ref,
        )


@router.delete(
    "/cost-centers/{cost_center_id}/assignments/{assignment_id}", status_code=204
)
async def delete_cost_center_assignment(
    cost_center_id: int,
    assignment_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> None:
    tenant_scope = _require_org_manager(ctx)
    row = await session.get(CostCenterAssignment, assignment_id)
    if (
        row is None
        or row.deleted_at is not None
        or row.cost_center_id != cost_center_id
    ):
        raise NotFoundException(
            message=f"Cost center assignment {assignment_id} not found"
        )
    if tenant_scope is not None and row.owner_principal_id != tenant_scope:
        raise ForbiddenException(message="Not permitted to delete assignment")
    with ManagementAudit(ctx, "cost_center.assignment.delete", request) as audit:
        audit.bind_tenant(row.owner_principal_id)
        row.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(row)
        await session.commit()
        audit.record("deleted", resource=row)


ReportDimension = Literal[
    "organization", "user", "api_key", "model", "cost_center", "meter_type", "day"
]


class BillingReportExportRequest(BaseModel):
    dimension: ReportDimension = "model"
    format: ExportFmt = "csv"
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    currency: Optional[str] = None
    owner_principal_id: Optional[int] = None


def _dimension_key_of(item: BillingLineItem, dimension: str) -> str:
    if dimension == "organization":
        return str(item.owner_principal_id or "platform")
    if dimension == "user":
        return str(item.user_id or "unknown")
    if dimension == "api_key":
        return str(item.api_key_id or "session")
    if dimension == "cost_center":
        return str(item.cost_center_id or "unassigned")
    if dimension == "meter_type":
        return item.meter_type
    if dimension == "day":
        return item.billing_date.isoformat()
    return item.target_key


async def _build_report_rows(
    session,
    ctx,
    *,
    dimension: str,
    start_date: Optional[date],
    end_date: Optional[date],
    currency: Optional[str],
    owner_principal_id: Optional[int],
) -> BillingReportPublic:
    org_scope, user_scope = _billing_scope(ctx)
    today = datetime.now(BILLING_TZ).date()
    eff_start = start_date or date(today.year, today.month, 1)
    eff_end = end_date or today
    stmt = _apply_line_filters(
        select(
            BillingLineItem.amount,
            BillingLineItem.currency,
            BillingLineItem.fx_version,
            BillingLineItem.fx_snapshot,
            BillingLineItem.billing_date,
            BillingLineItem.owner_principal_id,
            BillingLineItem.user_id,
            BillingLineItem.api_key_id,
            BillingLineItem.cost_center_id,
            BillingLineItem.meter_type,
            BillingLineItem.target_key,
        ).where(BillingLineItem.deleted_at.is_(None)),
        org_scope=org_scope,
        user_scope=user_scope,
        start_date=eff_start,
        end_date=eff_end,
        meter_type=None,
        owner_principal_id=owner_principal_id,
    )
    if currency:
        stmt = stmt.where(BillingLineItem.currency == currency)
    items = (await session.exec(stmt)).all()
    grouped = defaultdict(list)
    for it in items:
        key = (_dimension_key_of(it, dimension), it.currency or "USD")
        grouped[key].append(it)
    rows = [
        BillingReportRow(
            dimension_key=dim_key,
            currency=cur,
            amount=sum((Decimal(str(v.amount)) for v in vals), Decimal("0")),
            line_item_count=len(vals),
            fx_snapshot=total_value(vals),
        )
        for (dim_key, cur), vals in sorted(grouped.items())
    ]
    return BillingReportPublic(
        dimension=dimension,
        start_date=eff_start,
        end_date=eff_end,
        items=rows,
    )


@router.get("/report", response_model=BillingReportPublic)
async def get_billing_report(
    session: SessionDep,
    ctx: TenantContextDep,
    dimension: ReportDimension = "model",
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    currency: Optional[str] = None,
    owner_principal_id: Optional[DatabaseId] = None,
) -> BillingReportPublic:
    return await _build_report_rows(
        session,
        ctx,
        dimension=dimension,
        start_date=start_date,
        end_date=end_date,
        currency=currency,
        owner_principal_id=owner_principal_id,
    )


@router.post("/report/export")
async def export_billing_report(
    payload: BillingReportExportRequest,
    session: SessionDep,
    ctx: TenantContextDep,
) -> Response:
    report = await _build_report_rows(
        session,
        ctx,
        dimension=payload.dimension,
        start_date=payload.start_date,
        end_date=payload.end_date,
        currency=payload.currency,
        owner_principal_id=payload.owner_principal_id,
    )
    headers = ["Dimension", "Key", "Currency", "Amount", "Line Item Count", *FX_COLUMNS]
    rows = [
        [
            report.dimension,
            r.dimension_key,
            r.currency,
            r.amount,
            r.line_item_count,
            *export_values(r.fx_snapshot.model_dump() if r.fx_snapshot else None),
        ]
        for r in report.items
    ]
    return _export_tabular_response(
        payload.format, f"billing_report_{report.dimension}", headers, rows
    )


# ---------------------------------------------------------------------------
# Budgets
# ---------------------------------------------------------------------------


async def _budget_public(session, budget: BillingBudget) -> BillingBudgetPublic:
    period = current_month()
    start, end = _billing_period_bounds(period)
    stmt = select(
        BillingLineItem.amount,
        BillingLineItem.currency,
        BillingLineItem.fx_version,
        BillingLineItem.fx_snapshot,
    ).where(
        BillingLineItem.owner_principal_id == budget.owner_principal_id,
        BillingLineItem.currency == budget.currency,
        BillingLineItem.billing_date >= start,
        BillingLineItem.billing_date < end,
        BillingLineItem.deleted_at.is_(None),
    )
    if budget.cost_center_id is not None:
        stmt = stmt.where(BillingLineItem.cost_center_id == budget.cost_center_id)
    lines = (await session.exec(stmt)).all()
    spend = sum((Decimal(str(line.amount)) for line in lines), Decimal("0"))
    limit = Decimal(str(budget.monthly_limit))
    pct = round(float((spend / limit) * 100), 2) if limit > 0 else 0.0
    return BillingBudgetPublic(
        id=budget.id,
        owner_principal_id=budget.owner_principal_id,
        cost_center_id=budget.cost_center_id,
        name=budget.name,
        monthly_limit=limit,
        currency=budget.currency,
        warn_threshold_pct=budget.warn_threshold_pct,
        critical_threshold_pct=budget.critical_threshold_pct,
        current_spend=spend,
        fx_snapshot=total_value(lines),
        utilization_pct=pct,
        enabled=budget.enabled,
    )


@router.get("/budgets", response_model=List[BillingBudgetPublic])
async def list_budgets(
    session: SessionDep,
    ctx: TenantContextDep,
) -> List[BillingBudgetPublic]:
    tenant_scope = _require_org_manager(ctx)
    stmt = select(BillingBudget).where(BillingBudget.deleted_at.is_(None))
    if tenant_scope is not None:
        stmt = stmt.where(BillingBudget.owner_principal_id == tenant_scope)
    rows = (await session.exec(stmt.order_by(BillingBudget.id.desc()))).all()
    return [await _budget_public(session, r) for r in rows]


@router.post("/budgets", response_model=BillingBudgetPublic, status_code=201)
async def create_budget(
    payload: BillingBudgetCreate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> BillingBudgetPublic:
    tenant_scope = _require_org_manager(ctx)
    owner_org = tenant_scope if tenant_scope is not None else payload.owner_principal_id
    if owner_org is None:
        raise NotFoundException(message="owner_principal_id is required")
    with ManagementAudit(ctx, "billing_budget.create", request) as audit:
        audit.bind_tenant(owner_org)
        if payload.cost_center_id is not None:
            cc = await session.get(
                CostCenter, payload.cost_center_id, with_for_update=True
            )
            if (
                cc is None
                or cc.owner_principal_id != owner_org
                or cc.deleted_at is not None
                or not cc.enabled
            ):
                raise InvalidException(
                    message="Choose an active cost center in the budget organization"
                )
        budget = BillingBudget(
            owner_principal_id=owner_org,
            cost_center_id=payload.cost_center_id,
            name=payload.name,
            monthly_limit=payload.monthly_limit,
            currency=payload.currency,
            warn_threshold_pct=payload.warn_threshold_pct,
            critical_threshold_pct=payload.critical_threshold_pct,
            enabled=payload.enabled,
        )
        session.add(budget)
        await session.commit()
        await session.refresh(budget)
        audit.record("created", resource=budget)
        return await _budget_public(session, budget)


@router.put("/budgets/{budget_id}", response_model=BillingBudgetPublic)
async def update_budget(
    budget_id: int,
    payload: BillingBudgetUpdate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> BillingBudgetPublic:
    tenant_scope = _require_org_manager(ctx)
    with ManagementAudit(ctx, "billing_budget.update", request) as audit:
        budget = await session.get(BillingBudget, budget_id)
        if budget is None or budget.deleted_at is not None:
            raise NotFoundException(message=f"Budget {budget_id} not found")
        if tenant_scope is not None and budget.owner_principal_id != tenant_scope:
            raise ForbiddenException(message="Not permitted to update budget")
        audit.bind_tenant(budget.owner_principal_id)
        if payload.name is not None:
            budget.name = payload.name
        if payload.monthly_limit is not None:
            budget.monthly_limit = payload.monthly_limit
        if payload.warn_threshold_pct is not None:
            budget.warn_threshold_pct = payload.warn_threshold_pct
        if payload.critical_threshold_pct is not None:
            budget.critical_threshold_pct = payload.critical_threshold_pct
        if budget.warn_threshold_pct > budget.critical_threshold_pct:
            raise InvalidException(
                message="warn_threshold_pct must be <= critical_threshold_pct"
            )
        if payload.enabled is not None:
            budget.enabled = payload.enabled
        session.add(budget)
        await session.commit()
        await session.refresh(budget)
        audit.record("updated", resource=budget)
        return await _budget_public(session, budget)


@router.delete("/budgets/{budget_id}", status_code=204)
async def delete_budget(
    budget_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> None:
    tenant_scope = _require_org_manager(ctx)
    with ManagementAudit(ctx, "billing_budget.delete", request) as audit:
        budget = await session.get(BillingBudget, budget_id)
        if budget is None or budget.deleted_at is not None:
            raise NotFoundException(message=f"Budget {budget_id} not found")
        if tenant_scope is not None and budget.owner_principal_id != tenant_scope:
            raise ForbiddenException(message="Not permitted to delete budget")
        audit.bind_tenant(budget.owner_principal_id)
        budget.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(budget)
        await session.commit()
        audit.record("deleted", resource=budget)


# ---------------------------------------------------------------------------
# Summary, Breakdown & Export
# ---------------------------------------------------------------------------


@router.get("/summary", response_model=BillingSummaryPublic)
async def get_billing_summary(
    session: SessionDep,
    ctx: TenantContextDep,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    owner_principal_id: Optional[DatabaseId] = None,
    currency: Optional[str] = None,
) -> BillingSummaryPublic:
    org_scope, user_scope = _billing_scope(ctx)
    today = datetime.now(BILLING_TZ).date()
    eff_start = start_date or date(today.year, today.month, 1)
    eff_end = end_date or today
    stmt = _apply_line_filters(
        select(
            BillingLineItem.amount,
            BillingLineItem.currency,
            BillingLineItem.fx_version,
            BillingLineItem.fx_snapshot,
            BillingLineItem.meter_type,
        ).where(BillingLineItem.deleted_at.is_(None)),
        org_scope=org_scope,
        user_scope=user_scope,
        start_date=eff_start,
        end_date=eff_end,
        meter_type=None,
        owner_principal_id=owner_principal_id,
    )
    if currency:
        stmt = stmt.where(BillingLineItem.currency == currency)
    items = (await session.exec(stmt)).all()
    by_currency: Dict[str, Decimal] = {}
    meters, currencies = defaultdict(list), defaultdict(list)
    for item in items:
        meters[item.meter_type].append(item)
        currencies[item.currency].append(item)
        amt = Decimal(str(item.amount))
        item_cur = item.currency or "USD"
        by_currency[item_cur] = by_currency.get(item_cur, Decimal("0")) + amt
    primary_currency = currency or (
        next(iter(sorted(by_currency))) if by_currency else "CNY"
    )
    by_meter: Dict[str, Decimal] = {}
    for item in items:
        if (item.currency or "USD") != primary_currency:
            continue
        amt = Decimal(str(item.amount))
        by_meter[item.meter_type] = by_meter.get(item.meter_type, Decimal("0")) + amt
    total = by_currency.get(primary_currency, Decimal("0"))
    return BillingSummaryPublic(
        start_date=eff_start,
        end_date=eff_end,
        currency=primary_currency,
        total_amount=total,
        by_meter_type={k: str(v) for k, v in sorted(by_meter.items())},
        by_currency={k: str(v) for k, v in sorted(by_currency.items())},
        fx_snapshot=total_value(items),
        fx_by_meter={k: total_value(rows) for k, rows in sorted(meters.items())},
        fx_by_currency={k: total_value(rows) for k, rows in sorted(currencies.items())},
        line_item_count=len(items),
    )


@router.get("/breakdown", response_model=BillingLineItemsPublic)
async def get_billing_breakdown(
    session: SessionDep,
    ctx: TenantContextDep,
    page: int = _PAGE_QUERY,
    perPage: int = _PER_PAGE_QUERY,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    meter_type: Optional[str] = None,
    owner_principal_id: Optional[DatabaseId] = None,
) -> BillingLineItemsPublic:
    org_scope, user_scope = _billing_scope(ctx)
    stmt = _apply_line_filters(
        select(BillingLineItem).where(BillingLineItem.deleted_at.is_(None)),
        org_scope=org_scope,
        user_scope=user_scope,
        start_date=start_date,
        end_date=end_date,
        meter_type=meter_type,
        owner_principal_id=owner_principal_id,
    )
    total = int(
        (await session.exec(select(func.count()).select_from(stmt.subquery()))).one()
        or 0
    )
    rows = (
        await session.exec(
            stmt.order_by(BillingLineItem.id.desc())
            .offset((page - 1) * perPage)
            .limit(perPage)
        )
    ).all()
    return BillingLineItemsPublic(
        items=[_line_public(r) for r in rows],
        pagination=Pagination(
            page=page,
            perPage=perPage,
            total=total,
            totalPage=(total + perPage - 1) // perPage if total else 0,
        ),
    )


@router.post("/breakdown/export/estimate")
async def estimate_billing_breakdown_export(
    payload: BillingExportRequest,
    session: SessionDep,
    ctx: TenantContextDep,
) -> dict:
    org_scope, user_scope = _billing_scope(ctx)
    stmt = _apply_line_filters(
        select(func.count(BillingLineItem.id)).where(
            BillingLineItem.deleted_at.is_(None)
        ),
        org_scope=org_scope,
        user_scope=user_scope,
        start_date=payload.start_date,
        end_date=payload.end_date,
        meter_type=payload.meter_type,
        owner_principal_id=payload.owner_principal_id,
    )
    total = int((await session.exec(stmt)).one() or 0)
    return {"format": payload.format, "estimated_rows": total}


@router.post("/breakdown/export")
async def export_billing_breakdown(
    payload: BillingExportRequest,
    session: SessionDep,
    ctx: TenantContextDep,
) -> Response:
    org_scope, user_scope = _billing_scope(ctx)
    stmt = _apply_line_filters(
        select(BillingLineItem).where(BillingLineItem.deleted_at.is_(None)),
        org_scope=org_scope,
        user_scope=user_scope,
        start_date=payload.start_date,
        end_date=payload.end_date,
        meter_type=payload.meter_type,
        owner_principal_id=payload.owner_principal_id,
    ).order_by(BillingLineItem.id.asc())
    items = (await session.exec(stmt)).all()
    headers = [
        "ID",
        "Date",
        "Meter Type",
        "Organization ID",
        "User ID",
        "Target",
        "Resource",
        "Raw Quantity",
        "Included Quantity",
        "Billable Quantity",
        "Time Band",
        "Plan ID",
        "Unit Scale",
        "Unit Price",
        "Amount",
        "Currency",
        "Frozen",
        "Settled at (UTC)",
        *FX_COLUMNS,
    ]
    rows = [
        [
            it.id,
            it.billing_date.isoformat(),
            it.meter_type,
            it.owner_principal_id,
            it.user_id,
            it.target_key,
            it.resource_name,
            it.raw_quantity,
            it.included_quantity,
            it.raw_quantity - it.included_quantity,
            it.time_band,
            it.plan_id,
            it.unit_scale,
            it.unit_price,
            it.amount,
            it.currency,
            it.frozen,
            it.created_at.isoformat() if it.created_at else "",
            *export_values(it.fx_snapshot),
        ]
        for it in items
    ]
    return _export_tabular_response(payload.format, "billing_breakdown", headers, rows)


# ---------------------------------------------------------------------------
# Invoices
# ---------------------------------------------------------------------------


@router.get("/invoices", response_model=BillingInvoicesPublic)
async def list_invoices(
    session: SessionDep,
    ctx: TenantContextDep,
    page: int = _PAGE_QUERY,
    perPage: int = _PER_PAGE_QUERY,
    billing_period: Optional[str] = None,
) -> BillingInvoicesPublic:
    tenant_scope = _require_org_manager(ctx)
    stmt = select(BillingInvoice).where(BillingInvoice.deleted_at.is_(None))
    if tenant_scope is not None:
        stmt = stmt.where(BillingInvoice.owner_principal_id == tenant_scope)
    if billing_period:
        stmt = stmt.where(BillingInvoice.billing_period == billing_period)
    total = int(
        (await session.exec(select(func.count()).select_from(stmt.subquery()))).one()
        or 0
    )
    rows = (
        await session.exec(
            stmt.order_by(BillingInvoice.id.desc())
            .offset((page - 1) * perPage)
            .limit(perPage)
        )
    ).all()
    return BillingInvoicesPublic(
        items=[_invoice_public(r) for r in rows],
        pagination=Pagination(
            page=page,
            perPage=perPage,
            total=total,
            totalPage=(total + perPage - 1) // perPage if total else 0,
        ),
    )


@router.post("/invoices/generate", response_model=BillingInvoicePublic)
async def generate_invoice_endpoint(
    payload: GenerateInvoiceRequest,
    session: SessionDep,
    admin: PlatformAdminDep,
    ctx: TenantContextDep,
    request: Request,
) -> BillingInvoicePublic:
    with ManagementAudit(ctx, "billing_invoice.generate", request) as audit:
        require_scope(ctx, payload.owner_principal_id)
        audit.bind_tenant(payload.owner_principal_id)
        inv = await generate_monthly_invoice(
            session,
            owner_principal_id=payload.owner_principal_id,
            billing_period=payload.billing_period,
            currency=payload.currency,
        )
        await session.commit()
        await session.refresh(inv)
        audit.record("generated", resource=inv)
        return _invoice_public(inv)


@router.post("/invoices/{invoice_id}/recalculate", response_model=BillingInvoicePublic)
async def recalculate_invoice(
    invoice_id: int,
    session: SessionDep,
    admin: PlatformAdminDep,
    ctx: TenantContextDep,
    request: Request,
) -> BillingInvoicePublic:
    with ManagementAudit(ctx, "billing_invoice.recalculate", request) as audit:
        inv = await session.get(BillingInvoice, invoice_id)
        if inv is None or inv.deleted_at is not None:
            raise NotFoundException(message=f"Invoice {invoice_id} not found")
        require_scope(ctx, inv.owner_principal_id)
        if inv.status == InvoiceStatusEnum.ISSUED.value:
            raise ConflictException(message="Issued invoices cannot be recalculated")
        audit.bind_tenant(inv.owner_principal_id)
        updated = await generate_monthly_invoice(
            session,
            owner_principal_id=inv.owner_principal_id,
            billing_period=inv.billing_period,
            currency=inv.currency,
        )
        await session.commit()
        await session.refresh(updated)
        audit.record("recalculated", resource=updated)
        return _invoice_public(updated)


@router.post("/invoices/{invoice_id}/issue", response_model=BillingInvoicePublic)
async def issue_invoice(
    invoice_id: int,
    session: SessionDep,
    admin: PlatformAdminDep,
    ctx: TenantContextDep,
    request: Request,
) -> BillingInvoicePublic:
    with ManagementAudit(ctx, "billing_invoice.issue", request) as audit:
        inv = await session.get(BillingInvoice, invoice_id, with_for_update=True)
        if inv is None or inv.deleted_at is not None:
            raise NotFoundException(message=f"Invoice {invoice_id} not found")
        require_scope(ctx, inv.owner_principal_id)
        if inv.status == InvoiceStatusEnum.ISSUED.value:
            raise ConflictException(message="Invoice is already issued")
        if inv.billing_period >= current_month():
            raise ConflictException(message="Only a closed billing month can be issued")
        inv = await generate_monthly_invoice(
            session,
            owner_principal_id=inv.owner_principal_id,
            billing_period=inv.billing_period,
            currency=inv.currency,
        )
        audit.bind_tenant(inv.owner_principal_id)
        inv.status = InvoiceStatusEnum.ISSUED.value
        inv.issued_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(inv)
        items = (
            await session.exec(
                select(BillingLineItem).where(BillingLineItem.invoice_id == inv.id)
            )
        ).all()
        for it in items:
            it.frozen = True
            session.add(it)
        await session.commit()
        await session.refresh(inv)
        audit.record("issued", resource=inv)
        return _invoice_public(inv)


@router.get("/invoices/{invoice_id}/export")
async def export_invoice(
    invoice_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    format: ExportFmt = "csv",
) -> Response:
    tenant_scope = _require_org_manager(ctx)
    inv = await session.get(BillingInvoice, invoice_id)
    if inv is None or inv.deleted_at is not None:
        raise NotFoundException(message=f"Invoice {invoice_id} not found")
    if tenant_scope is not None and inv.owner_principal_id != tenant_scope:
        raise ForbiddenException(message="Not permitted to export this invoice")
    items = (
        await session.exec(
            select(BillingLineItem)
            .where(
                BillingLineItem.invoice_id == inv.id,
                BillingLineItem.deleted_at.is_(None),
            )
            .order_by(BillingLineItem.id.asc())
        )
    ).all()
    headers = [
        "ID",
        "Date",
        "Meter Type",
        "Target",
        "Resource",
        "Raw Quantity",
        "Included Quantity",
        "Billable Quantity",
        "Time Band",
        "Plan ID",
        "Unit Scale",
        "Unit Price",
        "Amount",
        "Currency",
        "Settled at (UTC)",
        *FX_COLUMNS,
    ]
    rows = [
        [
            it.id,
            it.billing_date.isoformat(),
            it.meter_type,
            it.target_key,
            it.resource_name,
            it.raw_quantity,
            it.included_quantity,
            it.raw_quantity - it.included_quantity,
            it.time_band,
            it.plan_id,
            it.unit_scale,
            it.unit_price,
            it.amount,
            it.currency,
            it.created_at.isoformat() if it.created_at else "",
            *export_values(it.fx_snapshot),
        ]
        for it in items
    ]
    return _export_tabular_response(
        format, f"invoice_{inv.billing_period}_{inv.id}", headers, rows
    )
