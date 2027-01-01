"""Pure price resolution shared by the ledger and the non-writing trial."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Optional

from tokenflash.schemas.billing import MeterTypeEnum, PricingScopeEnum
from tokenflash.schemas.billing_contracts import (
    CARD,
    FIXED_FEE,
    MACHINE,
    REQUEST,
    STORAGE,
    ContractItem,
    TrialLine,
    TrialRequest,
    TrialResult,
    family,
    market,
)
from tokenflash.schemas.tariff import PeakWindow

BILLING_TZ = timezone(timedelta(hours=8))
ZERO = Decimal(0)
ONE = Decimal(1)
QUANTUM = Decimal("0.00000001")


def utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def local(value: datetime) -> datetime:
    return utc(value).astimezone(BILLING_TZ)


def current_month() -> str:
    return datetime.now(BILLING_TZ).strftime("%Y-%m")


def subscription_months(first: datetime, last: datetime):
    """Inclusive local billing months. Empty months still incur the base fee."""
    cursor = local(first).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    until = local(last)
    while cursor <= until:
        yield cursor
        cursor = (cursor + timedelta(days=32)).replace(day=1)


def billing_amount(raw: Decimal, scale: Decimal, price: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 60
        result = (raw * price / scale).quantize(QUANTUM, rounding=ROUND_HALF_UP)
    if result < ZERO or result >= 10**12:
        raise ValueError("Amount is outside the supported money range")
    return result


def in_peak(at: datetime, peak: PeakWindow) -> bool:
    when = local(at)
    hour = when.hour
    if peak.start_hour < peak.end_hour:
        within = peak.start_hour <= hour < peak.end_hour
    else:
        within = hour >= peak.start_hour or hour < peak.end_hour
        if hour < peak.end_hour:
            when -= timedelta(days=1)
    return within and when.isoweekday() in peak.weekdays


def select_price(regular: Decimal, peak, at: datetime):
    if peak is None:
        return "standard", regular
    window = PeakWindow.model_validate(peak)
    if in_peak(at, window):
        return "peak", window.unit_price
    return "off_peak", regular


@dataclass(frozen=True)
class Charge:
    meter: str
    target: str
    raw: Decimal
    scale: Decimal
    unit_price: Decimal
    currency: str
    band: str
    at: datetime
    rate_id: Optional[int] = None
    plan_id: Optional[int] = None
    slot: Optional[int] = None
    quota: Decimal = ZERO

    def settle(self, used: Decimal = ZERO) -> TrialLine:
        included = min(self.raw, max(ZERO, self.quota - used))
        billable = self.raw - included
        return TrialLine(
            at=local(self.at),
            meter_type=self.meter,
            target_key=self.target,
            time_band=self.band,
            unit_scale=self.scale,
            unit_price=self.unit_price,
            raw_quantity=self.raw,
            included_quantity=included,
            billable_quantity=billable,
            amount=billing_amount(billable, self.scale, self.unit_price),
        )


def compute_quantities(seconds, cards=ZERO):
    elapsed = Decimal(seconds)
    result = {MACHINE: elapsed}
    if cards > 0:
        result[CARD] = elapsed * Decimal(cards)
    return result


def model_quantities(
    *,
    requests=1,
    inputs=0,
    cached=0,
    outputs=0,
    images=0,
    video=ZERO,
    audio=ZERO,
    characters=0,
    successful=True,
):
    if not successful:
        return {}
    inputs = max(0, inputs or 0)
    cached = max(0, min(inputs, cached or 0))
    quantities = {
        REQUEST: requests,
        MeterTypeEnum.TOKEN_PROMPT.value: inputs - cached,
        MeterTypeEnum.TOKEN_CACHED_PROMPT.value: cached,
        MeterTypeEnum.TOKEN_COMPLETION.value: outputs,
        MeterTypeEnum.MEDIA_IMAGE.value: images,
        MeterTypeEnum.MEDIA_VIDEO_SECOND.value: video,
        MeterTypeEnum.MEDIA_AUDIO_SECOND.value: audio,
        MeterTypeEnum.MEDIA_TTS_CHAR.value: characters,
    }
    return {
        key: Decimal(value) for key, value in quantities.items() if value and value > 0
    }


@dataclass(frozen=True)
class _Price:
    priority: int
    start: datetime
    end: Optional[datetime]
    item: ContractItem
    currency: str
    rate_id: Optional[int] = None
    plan_id: Optional[int] = None
    slot: Optional[int] = None

    @property
    def meter(self):
        return self.item.meter_type.value

    def charge(self, target, when, quantity):
        band, price = select_price(self.item.unit_price, self.item.peak, when)
        return Charge(
            self.meter,
            target,
            quantity,
            self.item.unit_scale,
            price,
            self.currency,
            band,
            when,
            self.rate_id,
            self.plan_id,
            self.slot,
            self.item.included_units * self.item.unit_scale,
        )


class TariffBook:
    """Index default, tenant and contract prices without cross-tenant fallback.

    Pick one charging mode first. When token meters are used, each of input,
    output and cache can still inherit its own less specific unit price.
    """

    def __init__(self, rates=(), plans=()):
        self._entries = {}
        for rate in rates:
            if not rate.enabled or rate.deleted_at is not None:
                continue
            tenant_rate = rate.scope_type == PricingScopeEnum.ORGANIZATION.value
            if tenant_rate and not rate.scope_id:
                continue
            if not tenant_rate and rate.scope_type != PricingScopeEnum.PLATFORM.value:
                continue
            item = ContractItem(
                meter_type=rate.meter_type,
                target_key=rate.target_key,
                unit_scale=rate.unit_scale,
                unit_price=rate.unit_price,
                peak=rate.peak,
            )
            entry = _Price(
                2 if tenant_rate else 0,
                utc(rate.effective_from),
                utc(rate.effective_to) if rate.effective_to else None,
                item,
                rate.currency,
                rate.id,
            )
            self._add(rate.scope_id if tenant_rate else None, entry)
        for plan in plans:
            if not plan.enabled or plan.deleted_at is not None:
                continue
            start = datetime.strptime(plan.first_month, "%Y-%m").replace(
                tzinfo=BILLING_TZ
            )
            end = None
            if plan.last_month:
                last = datetime.strptime(plan.last_month, "%Y-%m").replace(
                    tzinfo=BILLING_TZ
                )
                end = (last + timedelta(days=32)).replace(day=1)
            self.plan(
                plan.owner_principal_id,
                plan.id,
                plan.currency,
                [ContractItem.model_validate(it) for it in plan.items],
                start,
                end,
            )

    def _add(self, org, price):
        group = (org, price.item.target_key, market(price.meter))
        self._entries.setdefault(group, []).append(price)

    def plan(self, org, plan_id, currency, items, start, end=None):
        for slot, item in enumerate(items):
            self._add(
                org, _Price(4, start, end, item, currency, plan_id=plan_id, slot=slot)
            )

    def _matching(self, org, key, kind, at):
        result = []
        for owner in dict.fromkeys([org, None]):
            for target in dict.fromkeys([key, "*"]):
                for price in self._entries.get((owner, target, kind), []):
                    if price.start <= at and (not price.end or at < price.end):
                        result.append(price)
        return sorted(
            result,
            key=lambda p: (
                p.priority + int(p.item.target_key != "*"),
                p.start,
                p.rate_id or 0,
            ),
            reverse=True,
        )

    def price(self, org, key, at, kind, quantities):
        if not quantities:
            return []
        at = utc(at)
        eligible = self._matching(org, key, kind, at)
        # Select the family even if this particular call consumed zero units.
        # A free or cache-only volume request must not fall through to per-call.
        eligible = [p for p in eligible if p.meter != CARD or CARD in quantities]
        if not eligible:
            return []
        mode = family(eligible[0].meter)
        selected = {}
        for price in eligible:
            if family(price.meter) == mode and price.meter in quantities:
                selected.setdefault(price.meter, price)
        # Engines may report tokens alongside media. An explicitly priced
        # media result is the billed output, never a second prompt charge.
        if any(m.startswith("media_") for m in selected):
            selected = {m: p for m, p in selected.items() if m.startswith("media_")}
        return [p.charge(key, at, quantities[m]) for m, p in selected.items()]


def _trial_usage(event):
    point = local(event.at)
    if event.kind == "model":
        yield point, model_quantities(
            requests=event.requests,
            inputs=event.input_tokens,
            cached=event.cached_tokens,
            outputs=event.output_tokens,
            images=event.images,
            video=event.video_seconds,
            audio=event.audio_seconds,
            characters=event.tts_characters,
            successful=event.successful,
        )
        return
    end = point + timedelta(seconds=event.seconds)
    while point < end:
        until = min(
            end, point.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        )
        duration = Decimal(str((until - point).total_seconds()))
        if event.kind == "storage":
            yield point, {STORAGE: duration * event.mib}
        else:
            yield point, compute_quantities(duration, event.cards)
        point = until


def preview_charges(trial: TrialRequest) -> TrialResult:
    book = TariffBook()
    book.plan(
        1, 1, trial.currency, trial.items, datetime(1970, 1, 1, tzinfo=timezone.utc)
    )
    ledger = []
    excluded = 0
    unmatched = 0
    months = set()
    usage = []
    for event in trial.events:
        for point, quantities in _trial_usage(event):
            months.add(point.replace(day=1, hour=0, minute=0, second=0, microsecond=0))
            if not quantities:
                excluded += 1
                continue
            charges = book.price(1, event.target_key, point, event.kind, quantities)
            if not charges:
                unmatched += 1
            usage.extend(charges)
    if trial.monthly_fee is not None:
        for start in subscription_months(min(months), max(months)):
            usage.append(
                Charge(
                    FIXED_FEE,
                    "*",
                    ONE,
                    ONE,
                    trial.monthly_fee,
                    trial.currency,
                    "monthly",
                    start,
                )
            )
    consumed = {}
    for charge in sorted(usage, key=lambda c: (c.at, c.meter != FIXED_FEE)):
        key = (charge.slot, local(charge.at).strftime("%Y-%m"))
        row = charge.settle(consumed.get(key, ZERO))
        consumed[key] = consumed.get(key, ZERO) + row.included_quantity
        ledger.append(row)
    return TrialResult(
        currency=trial.currency,
        lines=ledger,
        total_amount=sum((r.amount for r in ledger), ZERO),
        unmatched=unmatched,
        excluded=excluded,
    )
