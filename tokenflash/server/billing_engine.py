"""Decimal-accurate billing rating engine, invoice generator, and budget loop."""

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import logging
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.schemas.billing import (
    BillingBudget,
    BillingInvoice,
    BillingLineItem,
    CostCenterAssignment,
    CostCenterAssignmentScopeEnum,
    InvoiceStatusEnum,
    PricingRate,
    PricingScopeEnum,
)
from tokenflash.server.billing_fx import total_value
from tokenflash.server.billing_pricing import local, utc, current_month
from tokenflash.server.billing_settlement import RatingBatch
from tokenflash.server.cache import delete_cache_by_key, register_key_invalidation_hook

logger = logging.getLogger(__name__)

PRICING_CACHE_KEY = "pricing"
_QUANT = Decimal("0.00000001")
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
    ts = utc(at_time)
    candidates: List[Tuple[int, datetime, PricingRate]] = []
    for rate in rates:
        if not rate.enabled or rate.deleted_at is not None:
            continue
        if rate.meter_type != meter_type:
            continue
        eff_from = utc(rate.effective_from)
        if eff_from > ts:
            continue
        if rate.effective_to is not None:
            eff_to = utc(rate.effective_to)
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
    candidates.sort(key=lambda item: (item[0], item[1], item[2].id or 0), reverse=True)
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


async def rate_metered_usage_rows(
    session: AsyncSession,
    rates: Optional[List[PricingRate]] = None,
    *,
    since: Optional[datetime] = None,
) -> int:
    """Charge one machine or its cards for each sealed instance bucket."""
    batch = await RatingBatch.load(session, rates)
    await batch.resources(since)
    return await batch.finish()


async def rate_model_usage_rows(
    session: AsyncSession,
    rates: Optional[List[PricingRate]] = None,
    today: Optional[date] = None,
    *,
    since_date: Optional[date] = None,
) -> int:
    batch = await RatingBatch.load(session, rates)
    await batch.models(since_date, today)
    return await batch.finish()


async def settle_usage(
    session: AsyncSession, now: datetime, lookback_days: int = 7
) -> int:
    """Post allowance-backed charges and flat fees atomically, including month rollover."""
    batch = await RatingBatch.load(session)
    if batch.empty:
        return 0
    at = local(now)
    await batch.monthly_fees(at.strftime("%Y-%m"))
    since = utc(now) - timedelta(days=lookback_days)
    await batch.resources(since)
    await batch.models(since.date(), at.date())
    return await batch.finish()


async def generate_monthly_invoice(
    session: AsyncSession,
    *,
    owner_principal_id: int,
    billing_period: str,
    currency: str = "CNY",
) -> BillingInvoice:
    """Create or recalculate a draft monthly invoice for one organization."""
    start, end = _billing_period_bounds(billing_period)
    existing = (
        await session.exec(
            select(BillingInvoice)
            .where(
                BillingInvoice.owner_principal_id == owner_principal_id,
                BillingInvoice.billing_period == billing_period,
                BillingInvoice.currency == currency,
                BillingInvoice.deleted_at.is_(None),
            )
            .with_for_update()
        )
    ).first()
    if existing is not None and existing.status == InvoiceStatusEnum.ISSUED.value:
        return existing

    items = (
        await session.exec(
            select(BillingLineItem).where(
                BillingLineItem.owner_principal_id == owner_principal_id,
                BillingLineItem.currency == currency,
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

    invoice.fx_snapshot = total_value(items).model_dump()
    for item in items:
        if item.invoice_id is None:
            item.invoice_id = invoice.id
            session.add(item)
    await session.flush()
    return invoice


async def evaluate_budgets(session: AsyncSession, period: Optional[str] = None) -> int:
    """Compare monthly spend against configured budgets and trigger alerts."""
    target_period = period or current_month()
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
            BillingLineItem.currency == budget.currency,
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
        from tokenflash.server.alert_engine import trigger_alert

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
    """Generate a distinct draft for each tenant, local month and currency."""
    ts = local(now or _utc_now())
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
            select(BillingInvoice.owner_principal_id, BillingInvoice.currency).where(
                BillingInvoice.billing_period == period,
                BillingInvoice.deleted_at.is_(None),
            )
        )
    ).all()
    existing_orgs = set(existing_rows)
    created = 0
    for org_id, currency in org_rows:
        if org_id is None or (org_id, currency) in existing_orgs:
            continue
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
        from tokenflash.server.db import async_session

        while True:
            try:
                now = _utc_now()
                async with async_session() as session:
                    rated = await settle_usage(session, now, self._lookback_days)
                    invoiced = await auto_generate_previous_month_invoices(
                        session, now=now
                    )
                    alerts = await evaluate_budgets(session)
                    if rated or invoiced or alerts:
                        await session.commit()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("BillingRatingWorker iteration failed")
            await asyncio.sleep(self._interval)
