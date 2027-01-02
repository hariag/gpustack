"""Apply contract terms to immutable usage and account for included units."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlmodel import select

from tokenflash.schemas.billing import (
    BillingInvoice,
    BillingLineItem,
    BillingPlan,
    CostCenter,
    CostCenterAssignment,
    InvoiceStatusEnum,
    PricingRate,
)
from tokenflash.schemas.billing_contracts import (
    FIXED_FEE,
    STORAGE,
    ContractItem,
)
from tokenflash.schemas.metered_usage import (
    METER_INSTANCE_UPTIME,
    METER_STORAGE_CAPACITY,
    RESOURCE_TYPE_GPU_INSTANCE,
    MeteredUsage,
)
from tokenflash.schemas.model_usage import ModelUsage, OperationEnum
from tokenflash.schemas.model_usage_details import ModelUsageDetails
from tokenflash.server.billing_fx import current_rate, value_line
from tokenflash.server.billing_pricing import (
    BILLING_TZ,
    ONE,
    ZERO,
    Charge,
    TariffBook,
    compute_quantities,
    local,
    model_quantities,
    subscription_months,
)


@dataclass(frozen=True)
class Source:
    table: str
    key: str
    owner: Optional[int]
    name: str
    user: Optional[int] = None
    api_key: Optional[int] = None


def _model_source(row, detail):
    return Source(
        "model_usage_details" if detail else "model_usages",
        str(row.id) if detail else f"model_usage:{row.id}",
        row.consumer_principal_id or row.owner_principal_id,
        row.model_name,
        row.user_id,
        row.api_key_id,
    )


def _inference_units(row, detail):
    successful = not detail or (
        row.completed and (row.status_code is None or 200 <= row.status_code < 300)
    )
    # A historical aggregate cannot establish successful request counts.
    return model_quantities(
        successful=successful,
        requests=row.request_count if detail else 0,
        inputs=row.prompt_token_count,
        cached=row.prompt_cached_token_count,
        outputs=row.completion_token_count,
        images=(
            row.media_count if row.operation == OperationEnum.IMAGE_GENERATION else 0
        ),
        video=Decimal(row.output_duration_ms or 0) / 1000,
        audio=Decimal(row.input_duration_ms or 0) / 1000,
        characters=row.input_characters,
    )


def _aggregate_identity(row):
    return (
        row.date,
        row.consumer_principal_id or row.owner_principal_id,
        row.user_id,
        row.api_key_id,
        row.model_name,
        row.operation,
    )


def _resource(row):
    if row.meter_key == METER_INSTANCE_UPTIME:
        count = (
            row.sku_count if row.resource_type == RESOURCE_TYPE_GPU_INSTANCE else ZERO
        )
        return "compute", compute_quantities(row.quantity, count)
    if row.meter_key == METER_STORAGE_CAPACITY:
        return "storage", {STORAGE: Decimal(row.quantity)}
    return None, {}


def _active(cls):
    return select(cls).where(cls.deleted_at.is_(None), cls.enabled.is_(True))


def _period_key(owner, at, currency):
    return owner, local(at).strftime("%Y-%m"), currency


def _invoice_map(invoices):
    return {
        (inv.owner_principal_id, inv.billing_period, inv.currency): inv
        for inv in invoices
    }


class RatingBatch:
    """One leader pass. Lookup prices once, then process bounded source pages."""

    def __init__(self, session, rates, plans, invoices, assignments, fx):
        self.session = session
        self.fx = fx
        self.plans = {plan.id: plan for plan in plans}
        self.book = TariffBook(rates, plans)
        self.invoices = _invoice_map(invoices)
        self.assignments = assignments
        self.touched = set()
        self.rated = 0
        self.empty = not rates and not plans

    @classmethod
    async def load(cls, session, rates=None):
        if rates is None:
            rates = (await session.exec(_active(PricingRate))).all()
        plans = (await session.exec(_active(BillingPlan))).all()
        if not rates and not plans:
            return cls(session, [], [], [], [], None)
        fx = await current_rate(session, lock=True)
        invoices = (
            await session.exec(
                select(BillingInvoice).where(BillingInvoice.deleted_at.is_(None))
            )
        ).all()
        assignments = (
            await session.exec(
                select(CostCenterAssignment)
                .join(CostCenter, CostCenter.id == CostCenterAssignment.cost_center_id)
                .where(
                    CostCenterAssignment.deleted_at.is_(None),
                    CostCenter.deleted_at.is_(None),
                    CostCenter.enabled.is_(True),
                    CostCenter.owner_principal_id.is_not_distinct_from(
                        CostCenterAssignment.owner_principal_id
                    ),
                )
            )
        ).all()
        return cls(session, rates, plans, invoices, assignments, fx)

    def _add(self, source, charge):
        from tokenflash.server.billing_engine import resolve_cost_center_id

        key = _period_key(source.owner, charge.at, charge.currency)
        invoice = self.invoices.get(key)
        if invoice and invoice.status == InvoiceStatusEnum.ISSUED.value:
            return
        result = charge.settle()
        cost_center = resolve_cost_center_id(
            self.assignments,
            org_id=source.owner,
            user_id=source.user,
            api_key_id=source.api_key,
            target_key=charge.target,
        )
        item = BillingLineItem(
            source_table=source.table,
            source_key=source.key,
            meter_type=charge.meter,
            billing_date=local(charge.at).date(),
            measured_at=charge.at,
            owner_principal_id=source.owner,
            user_id=source.user,
            api_key_id=source.api_key,
            cost_center_id=cost_center,
            target_key=charge.target,
            resource_name=source.name,
            raw_quantity=charge.raw,
            unit_scale=charge.scale,
            unit_price=charge.unit_price,
            amount=result.amount,
            currency=charge.currency,
            rate_id=charge.rate_id,
            time_band=charge.band,
            plan_id=charge.plan_id,
            plan_item=charge.slot,
            included_quantity=result.included_quantity,
            frozen=True,
        )
        value_line(item, self.fx)
        self.session.add(item)
        self.touched.add((charge.plan_id, key))
        self.rated += 1

    async def _pages(self, stmt, cls):
        last_id = 0
        while True:
            page = (
                await self.session.exec(
                    stmt.where(cls.id > last_id).order_by(cls.id).limit(500)
                )
            ).all()
            if not page:
                break
            yield page
            last_id = page[-1].id
            await self.session.flush()
            if len(page) < 500:
                break

    async def _known(self, table, keys):
        return set(
            (
                await self.session.exec(
                    select(BillingLineItem.source_key).where(
                        BillingLineItem.source_table == table,
                        BillingLineItem.source_key.in_(keys),
                        BillingLineItem.deleted_at.is_(None),
                    )
                )
            ).all()
        )

    async def resources(self, since=None):
        if self.empty:
            return
        stmt = select(MeteredUsage).where(
            MeteredUsage.sealed_at.is_not(None), MeteredUsage.deleted_at.is_(None)
        )
        if since is not None:
            stmt = stmt.where(MeteredUsage.sealed_at >= since)
        async for page in self._pages(stmt, MeteredUsage):
            records = []
            for row in page:
                target = row.sku or row.definition_snapshot or "*"
                original = (
                    f"{row.meter_key}:{row.resource_id}:"
                    f"{row.bucket_start.isoformat()}:{target}:{row.sku_count}"
                )
                # The immutable row id also supports long SKU names. Check
                # historical natural keys to keep earlier charges intact.
                records.append((row, target, original, f"bucket:{row.id}"))
            past = await self._known(
                "metered_usage", [v[2] for v in records if len(v[2]) <= 128]
            )
            known = await self._known("metered_usage", [v[3] for v in records])
            for row, target, original, key in records:
                if key in known or original in past or row.quantity <= 0:
                    continue
                kind, units = _resource(row)
                source = Source(
                    "metered_usage",
                    key,
                    row.consumer_principal_id or row.owner_principal_id,
                    row.instance_type_name or row.resource_name,
                    row.creator_id,
                )
                for charge in self.book.price(
                    source.owner, target, row.bucket_start, kind, units
                ):
                    self._add(source, charge)

    async def models(self, since_date=None, today=None):
        if self.empty:
            return
        details = select(ModelUsageDetails).where(
            ModelUsageDetails.deleted_at.is_(None)
        )
        rollups = select(ModelUsage)
        if since_date:
            details = details.where(ModelUsageDetails.date >= since_date)
            rollups = rollups.where(ModelUsage.date >= since_date)
        # Reconcile installations previously billed from daily rollups.
        # Never price both a rollup and its constituent requests.
        aggregate_rows = (await self.session.exec(rollups)).all()
        old_rows = {}
        for offset in range(0, len(aggregate_rows), 500):
            portion = aggregate_rows[offset : offset + 500]
            known = await self._known(
                "model_usages", [f"model_usage:{r.id}" for r in portion]
            )
            for r in portion:
                if f"model_usage:{r.id}" in known:
                    old_rows[_aggregate_identity(r)] = r.id
        seen = set()
        async for page in self._pages(details, ModelUsageDetails):
            known = await self._known("model_usage_details", [str(r.id) for r in page])
            for row in page:
                bucket = _aggregate_identity(row)
                seen.add(bucket)
                if str(row.id) in known or bucket in old_rows:
                    continue
                source = _model_source(row, True)
                at = row.completed_at or row.started_at or row.created_at
                for charge in self.book.price(
                    source.owner,
                    row.model_name,
                    at,
                    "model",
                    _inference_units(row, True),
                ):
                    self._add(source, charge)
        # Historical installations can predate individual request records.
        # Only price their settled volume for flat, non-contract rates.
        for row in aggregate_rows:
            bucket = _aggregate_identity(row)
            if (
                bucket in seen
                or bucket in old_rows
                or row.date >= (today or datetime.now(BILLING_TZ).date())
            ):
                continue
            source = _model_source(row, False)
            at = datetime.combine(row.date, datetime.min.time(), tzinfo=BILLING_TZ)
            for charge in self.book.price(
                source.owner, row.model_name, at, "model", _inference_units(row, False)
            ):
                if charge.plan_id is None and charge.band == "standard":
                    self._add(source, charge)

    async def monthly_fees(self, through):
        """Recover missing fixed fees even after more than one idle month.

        Use the same plan-month keys as immediate enrollment. Already posted
        lines and issued invoices remain immutable on every retry.
        """
        for plan in self.plans.values():
            end = min(through, plan.last_month or through)
            if plan.first_month > end:
                continue
            months = subscription_months(
                datetime.strptime(plan.first_month, "%Y-%m").replace(tzinfo=BILLING_TZ),
                datetime.strptime(end, "%Y-%m").replace(tzinfo=BILLING_TZ),
            )
            due = {f"{plan.id}:{start:%Y-%m}": start for start in months}
            keys = list(due)
            for index in range(0, len(keys), 500):
                posted = await self._known("billing_plans", keys[index : index + 500])
                for key in keys[index : index + 500]:
                    if key in posted:
                        continue
                    source = Source(
                        "billing_plans", key, plan.owner_principal_id, plan.name
                    )
                    charge = Charge(
                        FIXED_FEE,
                        plan.name,
                        ONE,
                        ONE,
                        plan.monthly_fee,
                        plan.currency,
                        "monthly",
                        due[key],
                        plan_id=plan.id,
                    )
                    self._add(source, charge)

    async def finish(self):
        from tokenflash.server.billing_engine import generate_monthly_invoice

        await self.session.flush()
        drafts = set()
        for plan_id, key in self.touched:
            if plan_id:
                await allocate_included(
                    self.session, self.plans[plan_id], key[1], self.fx
                )
            if self.invoices.get(key):
                drafts.add(key)
        await self.session.flush()
        for owner, period, currency in drafts:
            await generate_monthly_invoice(
                self.session,
                owner_principal_id=owner,
                billing_period=period,
                currency=currency,
            )
        return self.rated


async def allocate_included(session, plan, period, fx):
    """Honor deductions already posted at older rates before sorting this revision.

    A late usage event can consume only the allowance still available after
    prior rate revisions. Within the open revision keep event-time ordering.
    """

    from tokenflash.server.billing_engine import _billing_period_bounds

    start, end = _billing_period_bounds(period)
    stmt = (
        select(BillingLineItem)
        .where(
            BillingLineItem.plan_id == plan.id,
            BillingLineItem.plan_item.is_not(None),
            BillingLineItem.owner_principal_id == plan.owner_principal_id,
            BillingLineItem.currency == plan.currency,
            BillingLineItem.deleted_at.is_(None),
            BillingLineItem.billing_date >= start,
            BillingLineItem.billing_date < end,
        )
        .order_by(
            BillingLineItem.measured_at,
            BillingLineItem.source_table,
            BillingLineItem.source_key,
            BillingLineItem.id,
        )
    )
    quotas = [ContractItem.model_validate(v) for v in plan.items]
    consumed = {}
    previous = (
        stmt.with_only_columns(
            BillingLineItem.plan_item, BillingLineItem.included_quantity
        )
        .where(BillingLineItem.fx_version.is_distinct_from(fx.id))
        .order_by(None)
    )
    locked = await session.stream(previous.execution_options(yield_per=500))
    async for slot, units in locked:
        consumed[slot] = consumed.get(slot, ZERO) + units
    stmt = stmt.where(BillingLineItem.fx_version == fx.id)
    stream = await session.stream_scalars(stmt.execution_options(yield_per=500))
    async for line in stream:
        slot = line.plan_item
        allowance = quotas[slot].included_units * quotas[slot].unit_scale
        fact = Charge(
            line.meter_type,
            line.target_key,
            line.raw_quantity,
            line.unit_scale,
            line.unit_price,
            line.currency,
            line.time_band,
            line.measured_at,
            quota=allowance,
        )
        rated = fact.settle(consumed.get(slot, ZERO))
        consumed[slot] = consumed.get(slot, ZERO) + rated.included_quantity
        if (line.included_quantity, line.amount) != (
            rated.included_quantity,
            rated.amount,
        ):
            line.included_quantity = rated.included_quantity
            line.amount = rated.amount
            value_line(line, fx)
            session.add(line)
