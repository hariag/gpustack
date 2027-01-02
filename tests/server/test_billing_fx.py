"""Race the posting and publication transactions on independent connections."""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.schemas.billing_fx import BillingExchangeRate
from tokenflash.server.billing_fx import (
    current_rate,
    initial_rate,
    total_value,
    value_line,
)


def _sheet(prev, usd):
    return BillingExchangeRate(
        id=prev.id + 1,
        effective_at=datetime.now(timezone.utc),
        rates={**prev.rates, "USD": str(usd)},
        note="Concurrent publication",
    )


async def _sequence(engine):
    async with engine.begin() as conn:
        await conn.run_sync(BillingExchangeRate.__table__.create)
    async with AsyncSession(engine) as session:
        session.add(initial_rate())
        await session.commit()

    started = asyncio.Event()

    async def post():
        async with AsyncSession(engine) as session:
            started.set()
            sheet = await current_rate(session, lock=True)
            line = SimpleNamespace(
                currency="CNY", amount=Decimal("56"), unit_price=Decimal("0.00000001")
            )
            value_line(line, sheet)
            await session.commit()
            return line

    async def publish(expected, usd):
        async with AsyncSession(engine) as session:
            started.set()
            prev = await current_rate(session, publish=True)
            if prev.id != expected:
                return False
            session.add(_sheet(prev, usd))
            await session.commit()
            return True

    # Posting started before publication commits. Its first locked read must
    # wait for the new rate, including on SQLite which ignores FOR UPDATE.
    async with AsyncSession(engine) as session:
        prev = await current_rate(session, publish=True)
        session.add(_sheet(prev, 7))
        await session.flush()
        task = asyncio.create_task(post())
        await asyncio.wait_for(started.wait(), 3)
        done, _ = await asyncio.wait({task}, timeout=0.15)
        assert not done
        await session.commit()
        first = await asyncio.wait_for(task, 5)
        assert first.fx_version == 2
        assert first.fx_snapshot["amounts"]["USD"] == "8"

    # A publisher cannot overtake an open posting batch.
    started.clear()
    async with AsyncSession(engine) as session:
        assert (await current_rate(session, lock=True)).id == 2
        task = asyncio.create_task(publish(2, 8))
        await asyncio.wait_for(started.wait(), 3)
        done, _ = await asyncio.wait({task}, timeout=0.15)
        assert not done
        await session.commit()
        assert await asyncio.wait_for(task, 5)
    second = await post()
    assert second.fx_version == 3
    assert second.fx_snapshot["amounts"]["USD"] == "7"
    totals = total_value([first, second])
    assert totals.versions == [2, 3] and totals.amounts["USD"] == "15"

    # Exactly one operator can advance the same version.
    accepted = await asyncio.gather(*(publish(3, usd) for usd in [9, 10, 11, 12]))
    assert accepted.count(True) == 1
    async with AsyncSession(engine) as session:
        assert (
            await session.exec(
                select(BillingExchangeRate.id).order_by(BillingExchangeRate.id)
            )
        ).all() == [1, 2, 3, 4]
        assert (await current_rate(session)).id == 4
    assert total_value([first, second]) == totals


@pytest.mark.asyncio
async def test_sqlite_posting_cannot_be_overtaken_by_publication(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/fx.db")
    try:
        await _sequence(engine)
    finally:
        await engine.dispose()
