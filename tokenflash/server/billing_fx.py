"""Take one rate snapshot per posting transaction. Reads never reprice the ledger."""

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext

from sqlalchemy import false, update
from sqlmodel import select

from tokenflash.schemas.billing_fx import (
    BillingExchangeRate,
    BillingValuation,
    CURRENCIES,
)

# Immutable bootstrap v1. ECB 2026-12-31, CNY units per one foreign unit.
# https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html
# Cross rates: 7.0565 / (USD 1.0585, JPY 172.11, KRW 1406.06, EUR 1).
# These are display equivalents only. Debits, budgets and invoices use contract currency.
INITIAL_RATES = {
    "CNY": "1",
    "USD": "6.666509211148",
    "JPY": "0.040999941898",
    "KRW": "0.005018633629",
    "EUR": "7.0565",
}
_QUANTUM = Decimal("1e-20")


def initial_rate() -> BillingExchangeRate:
    return BillingExchangeRate(
        id=1,
        effective_at=datetime(2026, 12, 31, 15, tzinfo=timezone.utc),
        rates=dict(INITIAL_RATES),
        note="ECB 2026-12-31",
    )


async def current_rate(session, *, lock=False, publish=False):
    # A shared posting lock and an exclusive publishing lock meet at v1,
    # which is seeded by the migration. Never lock only a moving "latest" row.
    latest = (
        select(BillingExchangeRate).order_by(BillingExchangeRate.id.desc()).limit(1)
    )
    if lock or publish:
        if session.get_bind().dialect.name == "sqlite":
            # SQLite ignores SELECT FOR UPDATE. Acquire its writer reservation
            # before reading the head, without updating any historical row.
            await session.exec(
                update(BillingExchangeRate)
                .where(false())
                .values(id=BillingExchangeRate.id)
                .execution_options(synchronize_session=False)
            )
        else:
            await session.exec(
                select(BillingExchangeRate.id)
                .where(BillingExchangeRate.id == 1)
                .with_for_update(read=not publish)
            )
            # InnoDB locking reads see the just-committed head even if an
            # earlier SELECT in this transaction established a read view.
            latest = latest.with_for_update(read=not publish)
    head = (await session.exec(latest)).first()
    return head or initial_rate()


def _plain(amount: Decimal) -> str:
    value = format(amount, "f")
    return value.rstrip("0").rstrip(".") if "." in value else value


def convert(amount: Decimal, currency: str, quotes: dict[str, str]) -> dict[str, str]:
    """Use a single cross rate and round only once, well below ledger precision."""
    with localcontext() as ctx:
        ctx.prec = 64
        result = {currency: _plain(amount)}
        if currency in quotes:
            value = amount * Decimal(quotes[currency])
            for code in CURRENCIES:
                if code != currency:
                    result[code] = _plain(
                        (value / Decimal(quotes[code])).quantize(
                            _QUANTUM, rounding=ROUND_HALF_UP
                        )
                    )
        return result


def value_line(line, revision: BillingExchangeRate):
    line.fx_version = revision.id
    line.fx_snapshot = BillingValuation(
        versions=[revision.id],
        amounts=convert(Decimal(line.amount), line.currency, revision.rates),
        unit_prices=convert(Decimal(line.unit_price), line.currency, revision.rates),
        without_fx=int(line.currency not in revision.rates),
    ).model_dump()


def total_value(lines) -> BillingValuation:
    """Sum posted amounts per currency, never emit a partial converted total."""
    balances = defaultdict(Decimal)
    available = None
    versions = set()
    missing = 0
    with localcontext() as ctx:
        ctx.prec = 64
        for line in lines:
            snapshot = line.fx_snapshot or {}
            quotes = dict(snapshot.get("amounts", {}))
            # Older rows remain in their original currency with no invented date.
            quotes[line.currency] = str(line.amount)
            if line.fx_version is not None:
                versions.add(line.fx_version)
            if not line.fx_version or snapshot.get("without_fx") or len(quotes) == 1:
                missing += 1
            available = (
                set(quotes) if available is None else available.intersection(quotes)
            )
            for code in available:
                balances[code] += Decimal(quotes[code])
        return BillingValuation(
            amounts={code: _plain(balances[code]) for code in sorted(available or ())},
            versions=sorted(versions),
            without_fx=missing,
        )


FX_COLUMNS = ["FX versions", "Without FX", *(f"Amount {code}" for code in CURRENCIES)]


def export_values(snapshot) -> list:
    if not snapshot:
        return ["", 1, *["" for _ in CURRENCIES]]
    return [
        ",".join(map(str, snapshot["versions"])),
        snapshot.get("without_fx", 0),
        *(snapshot["amounts"].get(code, "") for code in CURRENCIES),
    ]
