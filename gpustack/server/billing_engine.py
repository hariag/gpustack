"""Decimal-accurate billing rating engine, invoice generator, and budget loop."""

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.schemas.billing import (
    BillingBudget,
    BillingInvoice,
    BillingLineItem,
    CostCenterAssignment,
    CostCenterAssignmentScopeEnum,
    InvoiceStatusEnum,
    MeterTypeEnum,
    PricingRate,
    PricingScopeEnum,
)
from gpustack.schemas.metered_usage import (
    METER_INSTANCE_UPTIME,
    METER_STORAGE_CAPACITY,
    MeteredUsage,
)
from gpustack.schemas.model_usage import ModelUsage
from gpustack.server.cache import delete_cache_by_key, register_key_invalidation_hook

logger = logging.getLogger(__name__)

PRICING_CACHE_KEY = "pricing"
_QUANT = Decimal("0.00000001")
_SECONDS_PER_HOUR = Decimal("3600")
_RATING_INTERVAL_SECONDS = 300.0


def invalidate_pricing_cache() -> None:
    pass


register_key_invalidation_hook(PRICING_CACHE_KEY, invalidate_pricing_cache)


async def broadcast_pricing_invalidation() -> None:
    await delete_cache_by_key(_key=PRICING_CACHE_KEY)


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_QUANT, rounding=ROUND_HALF_UP)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _billing_period_bounds(period: str) -> Tuple[date, date]:
    year, month = map(int, period.split("-"))
    start = date(year, month, 1)
    if month == 12:
        end = date(year + 1, 1, 1)
    else:
        end = date(year, month + 1, 1)
    return start, end


def resolve_effective_rate(
    rates: List[PricingRate],
    *,
    meter_type: str,
    target_key: str,
    at_time: datetime,
    org_id: Optional[int] = None,
) -> Optional[PricingRate]:
    """Select the highest-precedence active rate for a meter/target/instant.

    Precedence:
      1. org exact target_key
      2. org wildcard "*"
      3. platform exact target_key
      4. platform wildcard "*"
    """
    ts = at_time.replace(tzinfo=None) if at_time.tzinfo else at_time
    candidates: List[Tuple[int, datetime, PricingRate]] = []
    for rate in rates:
        if not rate.enabled or rate.deleted_at is not None:
            continue
        if rate.meter_type != meter_type:
            continue
        eff_from = (
            rate.effective_from.replace(tzinfo=None)
            if rate.effective_from.tzinfo
            else rate.effective_from
        )
        if eff_from > ts:
            continue
        if rate.effective_to is not None:
            eff_to = (
                rate.effective_to.replace(tzinfo=None)
                if rate.effective_to.tzinfo
                else rate.effective_to
            )
            if eff_to <= ts:
                continue
        if rate.target_key not in (target_key, "*"):
            continue
        is_exact = rate.target_key == target_key
        if (
            rate.scope_type == PricingScopeEnum.ORGANIZATION.value
            and org_id is not None
            and rate.scope_id == org_id
        ):
            rank = 4 if is_exact else 3
        elif rate.scope_type == PricingScopeEnum.PLATFORM.value:
            rank = 2 if is_exact else 1
        else:
            continue
        candidates.append((rank, eff_from, rate))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][2]


def resolve_cost_center_id(
    assignments: List[CostCenterAssignment],
    *,
    org_id: Optional[int],
    user_id: Optional[int],
    api_key_id: Optional[int],
    target_key: str,
) -> Optional[int]:
    """Resolve cost center using precedence: api_key > user > model > organization."""
    if not assignments:
        return None
    lookup: Dict[Tuple[Optional[int], str, str], int] = {}
    for row in assignments:
        if row.deleted_at is not None:
            continue
        lookup[(row.owner_principal_id, row.scope_type, row.target_ref)] = (
            row.cost_center_id
        )
    candidates: List[Tuple[str, Optional[str]]] = [
        (
            CostCenterAssignmentScopeEnum.API_KEY.value,
            str(api_key_id) if api_key_id is not None else None,
        ),
        (
            CostCenterAssignmentScopeEnum.USER.value,
            str(user_id) if user_id is not None else None,
        ),
        (CostCenterAssignmentScopeEnum.MODEL.value, target_key),
        (
            CostCenterAssignmentScopeEnum.ORGANIZATION.value,
            str(org_id) if org_id is not None else None,
        ),
    ]
    for scope_type, ref in candidates:
        if ref is None:
            continue
        if (org_id, scope_type, ref) in lookup:
            return lookup[(org_id, scope_type, ref)]
        if (None, scope_type, ref) in lookup:
            return lookup[(None, scope_type, ref)]
    return None


def _compute_amount(
    raw_quantity: Decimal, unit_scale: Decimal, unit_price: Decimal
) -> Decimal:
    return _quantize((raw_quantity / unit_scale) * unit_price)


async def _upsert_line_item(
    session: AsyncSession,
    *,
    source_table: str,
    source_key: str,
    meter_type: str,
    billing_date: date,
    owner_principal_id: Optional[int],
    user_id: Optional[int],
    target_key: str,
    resource_name: Optional[str],
    raw_quantity: Decimal,
    rate: PricingRate,
    frozen: bool,
    api_key_id: Optional[int] = None,
    cost_center_id: Optional[int] = None,
) -> Optional[BillingLineItem]:
    existing = (
        await session.exec(
            select(BillingLineItem).where(
                BillingLineItem.source_table == source_table,
                BillingLineItem.source_key == source_key,
                BillingLineItem.meter_type == meter_type,
                BillingLineItem.deleted_at.is_(None),
            )
        )
    ).first()
    amount = _compute_amount(raw_quantity, rate.unit_scale, rate.unit_price)
    if existing is not None:
        if existing.frozen or existing.invoice_id is not None:
            return None
        existing.raw_quantity = _quantize(raw_quantity)
        existing.unit_scale = _quantize(rate.unit_scale)
        existing.unit_price = _quantize(rate.unit_price)
        existing.amount = amount
        existing.rate_id = rate.id
        existing.api_key_id = api_key_id
        existing.cost_center_id = cost_center_id
        existing.frozen = frozen
        session.add(existing)
        return existing

    item = BillingLineItem(
        source_table=source_table,
        source_key=source_key,
        meter_type=meter_type,
        billing_date=billing_date,
        owner_principal_id=owner_principal_id,
        user_id=user_id,
        api_key_id=api_key_id,
        cost_center_id=cost_center_id,
        target_key=target_key,
        resource_name=resource_name,
        raw_quantity=_quantize(raw_quantity),
        unit_scale=_quantize(rate.unit_scale),
        unit_price=_quantize(rate.unit_price),
        amount=amount,
        currency=rate.currency,
        rate_id=rate.id,
        frozen=frozen,
    )
    session.add(item)
    return item


async def rate_metered_usage_rows(
    session: AsyncSession,
    rates: Optional[List[PricingRate]] = None,
    *,
    since: Optional[datetime] = None,
) -> int:
    """Rate only sealed ``metered_usage`` buckets using pure Decimal math."""
    active_rates = (
        rates
        if rates is not None
        else (
            await session.exec(
                select(PricingRate).where(
                    PricingRate.deleted_at.is_(None),
                    PricingRate.enabled.is_(True),
                )
            )
        ).all()
    )
    if not active_rates:
        return 0
    stmt = select(MeteredUsage).where(
        MeteredUsage.sealed_at.is_not(None),
        MeteredUsage.deleted_at.is_(None),
    )
    if since is not None:
        stmt = stmt.where(MeteredUsage.sealed_at >= since)
    rows = (await session.exec(stmt)).all()
    assignments: List[CostCenterAssignment] = []
    if rows:
        assignments = (
            await session.exec(
                select(CostCenterAssignment).where(
                    CostCenterAssignment.deleted_at.is_(None)
                )
            )
        ).all()
    rated = 0
    for row in rows:
        if row.meter_key == METER_INSTANCE_UPTIME:
            meter_type = MeterTypeEnum.GPU_INSTANCE_SKU.value
            raw_qty = Decimal(str(row.quantity)) * Decimal(str(row.sku_count))
        elif row.meter_key == METER_STORAGE_CAPACITY:
            meter_type = MeterTypeEnum.STORAGE_SKU.value
            raw_qty = Decimal(str(row.quantity))
        else:
            continue
        target_key = row.sku or row.definition_snapshot or "*"
        org_id = row.consumer_principal_id or row.owner_principal_id
        rate = resolve_effective_rate(
            active_rates,
            meter_type=meter_type,
            target_key=target_key,
            at_time=row.bucket_start,
            org_id=org_id,
        )
        if rate is None:
            continue
        source_key = (
            f"{row.meter_key}:{row.resource_id}:"
            f"{row.bucket_start.isoformat()}:{target_key}:{row.sku_count}"
        )
        cc_id = resolve_cost_center_id(
            assignments,
            org_id=org_id,
            user_id=row.creator_id,
            api_key_id=None,
            target_key=target_key,
        )
        res = await _upsert_line_item(
            session,
            source_table="metered_usage",
            source_key=source_key,
            meter_type=meter_type,
            billing_date=row.bucket_start.date(),
            owner_principal_id=org_id,
            user_id=row.creator_id,
            target_key=target_key,
            resource_name=row.instance_type_name or row.resource_name,
            raw_quantity=raw_qty,
            rate=rate,
            frozen=True,
            cost_center_id=cc_id,
        )
        if res is not None:
            rated += 1
    if rated:
        await session.flush()
    return rated


def _model_usage_meter_quantities(row: ModelUsage) -> List[Tuple[str, Decimal]]:
    items: List[Tuple[str, Decimal]] = []
    cached = int(row.prompt_cached_token_count or 0)
    uncached_prompt = max(0, int(row.prompt_token_count or 0) - cached)
    completion = int(row.completion_token_count or 0)
    if uncached_prompt > 0:
        items.append((MeterTypeEnum.TOKEN_PROMPT.value, Decimal(uncached_prompt)))
    if cached > 0:
        items.append((MeterTypeEnum.TOKEN_CACHED_PROMPT.value, Decimal(cached)))
    if completion > 0:
        items.append((MeterTypeEnum.TOKEN_COMPLETION.value, Decimal(completion)))
    if row.media_count and row.operation and row.operation.value == "image_generation":
        items.append((MeterTypeEnum.MEDIA_IMAGE.value, Decimal(int(row.media_count))))
    if row.output_duration_ms and row.output_duration_ms > 0:
        items.append(
            (
                MeterTypeEnum.MEDIA_VIDEO_SECOND.value,
                Decimal(row.output_duration_ms) / Decimal("1000"),
            )
        )
    if row.input_duration_ms and row.input_duration_ms > 0:
        items.append(
            (
                MeterTypeEnum.MEDIA_AUDIO_SECOND.value,
                Decimal(row.input_duration_ms) / Decimal("1000"),
            )
        )
    if row.input_characters and row.input_characters > 0:
        items.append(
            (MeterTypeEnum.MEDIA_TTS_CHAR.value, Decimal(int(row.input_characters)))
        )
    return items


async def rate_model_usage_rows(
    session: AsyncSession,
    rates: Optional[List[PricingRate]] = None,
    today: Optional[date] = None,
    *,
    since_date: Optional[date] = None,
) -> int:
    """Rate ``model_usages`` rows separating cached vs uncached prompt tokens."""
    active_rates = (
        rates
        if rates is not None
        else (
            await session.exec(
                select(PricingRate).where(
                    PricingRate.deleted_at.is_(None),
                    PricingRate.enabled.is_(True),
                )
            )
        ).all()
    )
    if not active_rates:
        return 0
    ref_today = today or _utc_now().date()
    stmt = select(ModelUsage)
    if since_date is not None:
        stmt = stmt.where(ModelUsage.date >= since_date)
    rows = (await session.exec(stmt)).all()
    assignments: List[CostCenterAssignment] = []
    if rows:
        assignments = (
            await session.exec(
                select(CostCenterAssignment).where(
                    CostCenterAssignment.deleted_at.is_(None)
                )
            )
        ).all()
    rated = 0
    for row in rows:
        at_time = datetime(row.date.year, row.date.month, row.date.day)
        org_id = row.consumer_principal_id or row.owner_principal_id
        api_key_id = getattr(row, "api_key_id", None)
        cc_id = resolve_cost_center_id(
            assignments,
            org_id=org_id,
            user_id=row.user_id,
            api_key_id=api_key_id,
            target_key=row.model_name,
        )
        for meter_type, raw_qty in _model_usage_meter_quantities(row):
            rate = resolve_effective_rate(
                active_rates,
                meter_type=meter_type,
                target_key=row.model_name,
                at_time=at_time,
                org_id=org_id,
            )
            if rate is None:
                continue
            source_key = f"model_usage:{row.id}"
            res = await _upsert_line_item(
                session,
                source_table="model_usages",
                source_key=source_key,
                meter_type=meter_type,
                billing_date=row.date,
                owner_principal_id=org_id,
                user_id=row.user_id,
                target_key=row.model_name,
                resource_name=row.model_name,
                raw_quantity=raw_qty,
                rate=rate,
                frozen=row.date < ref_today,
                api_key_id=api_key_id,
                cost_center_id=cc_id,
            )
            if res is not None:
                rated += 1
    if rated:
        await session.flush()
    return rated


async def generate_monthly_invoice(
    session: AsyncSession,
    *,
    owner_principal_id: int,
    billing_period: str,
    currency: str = "USD",
) -> BillingInvoice:
    """Create or recalculate a draft monthly invoice for one organization."""
    start, end = _billing_period_bounds(billing_period)
    existing = (
        await session.exec(
            select(BillingInvoice).where(
                BillingInvoice.owner_principal_id == owner_principal_id,
                BillingInvoice.billing_period == billing_period,
                BillingInvoice.deleted_at.is_(None),
            )
        )
    ).first()
    if existing is not None and existing.status == InvoiceStatusEnum.ISSUED.value:
        return existing

    items = (
        await session.exec(
            select(BillingLineItem).where(
                BillingLineItem.owner_principal_id == owner_principal_id,
                BillingLineItem.billing_date >= start,
                BillingLineItem.billing_date < end,
                BillingLineItem.deleted_at.is_(None),
            )
        )
    ).all()
    total = Decimal("0")
    by_meter: Dict[str, Decimal] = {}
    for item in items:
        amt = Decimal(str(item.amount))
        total += amt
        by_meter[item.meter_type] = by_meter.get(item.meter_type, Decimal("0")) + amt
    breakdown = {k: str(_quantize(v)) for k, v in sorted(by_meter.items())}

    if existing is None:
        invoice = BillingInvoice(
            owner_principal_id=owner_principal_id,
            billing_period=billing_period,
            status=InvoiceStatusEnum.DRAFT.value,
            currency=currency,
            total_amount=_quantize(total),
            line_item_count=len(items),
            breakdown=breakdown,
        )
        session.add(invoice)
        await session.flush()
    else:
        invoice = existing
        invoice.total_amount = _quantize(total)
        invoice.line_item_count = len(items)
        invoice.breakdown = breakdown
        session.add(invoice)
        await session.flush()

    for item in items:
        if item.invoice_id is None:
            item.invoice_id = invoice.id
            session.add(item)
    await session.flush()
    return invoice


async def evaluate_budgets(session: AsyncSession, period: Optional[str] = None) -> int:
    """Compare monthly spend against configured budgets and trigger alerts."""
    target_period = period or _utc_now().strftime("%Y-%m")
    start, end = _billing_period_bounds(target_period)
    budgets = (
        await session.exec(
            select(BillingBudget).where(
                BillingBudget.enabled.is_(True),
                BillingBudget.deleted_at.is_(None),
            )
        )
    ).all()
    alerts_fired = 0
    for budget in budgets:
        stmt = select(func.coalesce(func.sum(BillingLineItem.amount), 0)).where(
            BillingLineItem.owner_principal_id == budget.owner_principal_id,
            BillingLineItem.billing_date >= start,
            BillingLineItem.billing_date < end,
            BillingLineItem.deleted_at.is_(None),
        )
        if budget.cost_center_id is not None:
            stmt = stmt.where(BillingLineItem.cost_center_id == budget.cost_center_id)
        spend = Decimal(str((await session.exec(stmt)).one() or 0))
        limit = Decimal(str(budget.monthly_limit))
        pct = float((spend / limit) * 100) if limit > 0 else 0.0
        target_pct = 0
        severity = "warning"
        if pct >= 100.0:
            target_pct = 100
            severity = "critical"
        elif pct >= budget.critical_threshold_pct:
            target_pct = budget.critical_threshold_pct
            severity = "critical"
        elif pct >= budget.warn_threshold_pct:
            target_pct = budget.warn_threshold_pct
        if budget.last_alert_period != target_period:
            budget.last_alert_pct = 0
            budget.last_alert_period = target_period
        if target_pct <= budget.last_alert_pct:
            continue
        budget.last_alert_pct = target_pct
        session.add(budget)
        from gpustack.server.alert_engine import trigger_alert

        evt = await trigger_alert(
            session,
            rule_type="budget_threshold",
            dedup_key=f"budget:{budget.id}:{target_period}:{target_pct}",
            severity=severity,
            title=f"Budget '{budget.name}' reached {target_pct}%",
            message=(
                f"Spend {spend:.2f} {budget.currency} reached {pct:.1f}% "
                f"of monthly limit {limit:.2f} {budget.currency}."
            ),
            owner_principal_id=budget.owner_principal_id,
            payload={
                "budget_id": budget.id,
                "period": target_period,
                "spend": str(_quantize(spend)),
                "limit": str(_quantize(limit)),
                "utilization_pct": round(pct, 2),
            },
            deliver=True,
        )
        if evt is not None:
            alerts_fired += 1
    if alerts_fired:
        await session.flush()
    return alerts_fired


async def auto_generate_previous_month_invoices(
    session: AsyncSession, now: Optional[datetime] = None
) -> int:
    """Generate draft invoices for the previous UTC month if not yet created."""
    ts = now or _utc_now()
    prev_year = ts.year - 1 if ts.month == 1 else ts.year
    prev_month = 12 if ts.month == 1 else ts.month - 1
    period = f"{prev_year:04d}-{prev_month:02d}"
    start, end = _billing_period_bounds(period)
    org_rows = (
        await session.exec(
            select(BillingLineItem.owner_principal_id, BillingLineItem.currency)
            .where(
                BillingLineItem.billing_date >= start,
                BillingLineItem.billing_date < end,
                BillingLineItem.owner_principal_id.is_not(None),
                BillingLineItem.deleted_at.is_(None),
            )
            .distinct()
        )
    ).all()
    if not org_rows:
        return 0
    existing_rows = (
        await session.exec(
            select(BillingInvoice.owner_principal_id).where(
                BillingInvoice.billing_period == period,
                BillingInvoice.deleted_at.is_(None),
            )
        )
    ).all()
    existing_orgs = set(existing_rows)
    created = 0
    seen: set[int] = set()
    for org_id, currency in org_rows:
        if org_id is None or org_id in existing_orgs or org_id in seen:
            continue
        seen.add(org_id)
        await generate_monthly_invoice(
            session,
            owner_principal_id=org_id,
            billing_period=period,
            currency=currency or "USD",
        )
        created += 1
    if created:
        await session.flush()
    return created


class BillingRatingWorker:
    """Leader-only worker rating sealed usage rows, invoicing, and checking budgets."""

    def __init__(
        self,
        interval_seconds: float = _RATING_INTERVAL_SECONDS,
        lookback_days: int = 7,
    ):
        self._interval = interval_seconds
        self._lookback_days = lookback_days

    async def run(self) -> None:
        from gpustack.server.db import async_session

        while True:
            try:
                now = _utc_now()
                since_dt = now - timedelta(days=self._lookback_days)
                since_d = since_dt.date()
                async with async_session() as session:
                    rated_m = await rate_metered_usage_rows(session, since=since_dt)
                    rated_t = await rate_model_usage_rows(session, since_date=since_d)
                    invoiced = await auto_generate_previous_month_invoices(
                        session, now=now
                    )
                    alerts = await evaluate_budgets(session)
                    if rated_m or rated_t or invoiced or alerts:
                        await session.commit()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("BillingRatingWorker iteration failed")
            await asyncio.sleep(self._interval)
