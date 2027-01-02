"""Exercise real price selection, settlement and account boundaries on disposable data."""

from datetime import date, datetime
from decimal import Decimal as D
from importlib import import_module
from types import SimpleNamespace

import pytest
import pytest_asyncio
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.api import exceptions
from tokenflash.routes import billing as routes
from tokenflash.schemas.billing_fx import BillingExchangeRate
from tokenflash.schemas.billing import (
    BillingLineItem,
    BillingInvoice,
    BillingPlan,
    CostCenter,
    CostCenterAssignment,
    PricingRate,
    PricingRateCreate,
)
from tokenflash.schemas.billing_contracts import (
    CARD,
    MACHINE,
    REQUEST,
    FIXED_FEE,
    ContractItem,
    PlanCreate,
    TrialRequest,
)
from tokenflash.schemas.metered_usage import MeteredUsage, METER_INSTANCE_UPTIME
from tokenflash.schemas.model_usage import ModelUsage, OperationEnum
from tokenflash.schemas.model_usage_details import ModelUsageDetails
from tokenflash.schemas.principals import Principal, PrincipalType, OrgRole
from tokenflash.server.billing_engine import (
    generate_monthly_invoice,
    settle_usage,
    auto_generate_previous_month_invoices,
)
from tokenflash.server.billing_pricing import (
    TariffBook,
    preview_charges,
    current_month,
    model_quantities,
)
from tokenflash.server.deps import get_session, get_tenant_context

MON = "2027-01-04T17:30:00+08:00"
START = datetime(2026, 12, 1)
NOW = datetime(2027, 1, 5)
PEAK = dict(start_hour=18, end_hour=23, weekdays=[1, 2, 3, 4, 5], unit_price="5")


def term(meter, price, **kw):
    return dict(meter_type=meter, unit_price=price, **kw)


def fact(kind="model", at=MON, **kw):
    return dict(at=at, kind=kind, **kw)


def trial(items, events, **kw):
    return preview_charges(TrialRequest(items=items, events=events, **kw))


@pytest.mark.parametrize(
    "meter,cards,price,amount",
    [
        (MACHINE, 0, 8, "12"),
        (MACHINE, 4, 8, "12"),
        (CARD, 4, 3, "18"),
        (CARD, "0.5", 3, "2.25"),
        (CARD, 0, 3, "0"),
    ],
)
def test_instance_and_card_hour(meter, cards, price, amount):
    result = trial([term(meter, price)], [fact("compute", seconds=5400, cards=cards)])
    assert result.total_amount == D(amount)
    assert all(row.unit_scale == 3600 for row in result.lines)
    assert (
        PricingRateCreate(**term(meter, price), effective_from=MON).unit_scale == 3600
    )


def test_hourly_proration_and_overnight_window():
    result = trial([term(CARD, 2, peak=PEAK)], [fact("compute", seconds=5400, cards=4)])
    assert [(r.time_band, r.amount) for r in result.lines] == [
        ("off_peak", 4),
        ("peak", 20),
    ]
    overnight = dict(PEAK, start_hour=22, end_hour=6, weekdays=[1])
    times = ["04T13:59", "04T14:00", "04T20:30", "04T22:00", "05T14:00"]
    events = [fact(at=f"2027-01-{t}:00Z") for t in times]
    result = trial([term(REQUEST, 1, peak=overnight)], events)
    assert [r.amount for r in result.lines] == [1, 5, 5, 1, 1]


@pytest.mark.parametrize(
    "mode,price,total",
    [
        (REQUEST, "0.1", "0.1"),
        ("media_image", "0.4", "1.2"),
    ],
)
def test_success_and_actual_images(mode, price, total):
    result = trial(
        [term(mode, price)],
        [fact(images=3, input_tokens=200), fact(images=5, successful=False)],
    )
    assert len(result.lines) == 1 and result.excluded == 1
    assert result.total_amount == D(total)


def token_terms():
    return [
        term("token_prompt", 1, unit_scale=1000),
        term("token_cached_prompt", "0.25", unit_scale=1000),
        term("token_completion", 2, unit_scale=1000),
    ]


def test_cache_is_part_of_the_input():
    result = trial(
        token_terms(), [fact(input_tokens=1000, cached_tokens=400, output_tokens=500)]
    )
    assert result.total_amount == D("1.70")
    assert {line.meter_type: line.raw_quantity for line in result.lines} == {
        "token_prompt": 600,
        "token_completion": 500,
        "token_cached_prompt": 400,
    }
    assert model_quantities(inputs=20, cached=35) == {
        REQUEST: 1,
        "token_cached_prompt": 20,
    }


def test_trial_includes_idle_months_regardless_of_event_order():
    result = trial(
        [term(REQUEST, "0.5", included_units=10)],
        [
            fact(at="2027-03-02T17:30:00+08:00", requests=8),
            fact(at="2027-01-04T17:30:00+08:00", requests=8),
        ],
        monthly_fee=39,
    )
    assert result.total_amount == 117
    fees = [r for r in result.lines if r.meter_type == FIXED_FEE]
    assert [r.at.strftime("%Y-%m-%d") for r in fees] == [
        "2027-01-01",
        "2027-02-01",
        "2027-03-01",
    ]
    assert all(r.amount == 39 for r in fees)


def test_monthly_renewal_and_split_bucket():
    result = trial(
        [term(REQUEST, "0.5", included_units=10)],
        [
            fact(at="2027-01-31T23:59:00+08:00", requests=14),
            fact(at="2027-02-01T00:00:00+08:00", requests=3),
        ],
        monthly_fee=39,
    )
    assert [r.amount for r in result.lines] == [39, 2, 39, 0]
    result = trial(
        [term(CARD, 2, included_units=1)],
        [fact("compute", at="2027-01-31T23:30:00+08:00", cards=4, seconds=3600)],
        monthly_fee=10,
    )
    assert [r.amount for r in result.lines] == [10, 2, 10, 2]


@pytest.mark.parametrize(
    "items",
    [
        [term(MACHINE, 2), term(CARD, 1)],
        [term(REQUEST, 1), term("media_image", 1)],
        [term(REQUEST, 1), *token_terms()],
        [term(CARD, 1), term(CARD, 2)],
        [term(CARD, 1, peak=dict(PEAK, end_hour=18))],
        [term(REQUEST, 1, peak=dict(PEAK, weekdays=[1, 1]))],
        [term(REQUEST, -1)],
        [term(REQUEST, 1, unit_scale=0)],
        [term(REQUEST, 1, included_units=4)],
    ],
)
def test_reject_ambiguous_or_invalid_terms(items):
    with pytest.raises(ValidationError):
        trial(items, [fact()])


def test_scope_overrides_without_double_charging():
    platform = PricingRate(**term(REQUEST, 2), effective_from=START, target_key="paint")
    local = PricingRate(
        **term("media_image", 3),
        scope_type="organization",
        scope_id=5,
        effective_from=START,
    )
    book = TariffBook([platform, local])
    facts = model_quantities(images=3, inputs=200)
    assert [r.settle().amount for r in book.price(5, "paint", NOW, "model", facts)] == [
        9
    ]
    assert [r.settle().amount for r in book.price(7, "paint", NOW, "model", facts)] == [
        2
    ]
    assert not book.price(5, "paint", NOW, "model", model_quantities())


@pytest_asyncio.fixture
async def ledger():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    types = [
        PricingRate,
        BillingPlan,
        BillingExchangeRate,
        BillingLineItem,
        BillingInvoice,
        CostCenter,
        CostCenterAssignment,
        MeteredUsage,
        ModelUsage,
        ModelUsageDetails,
        Principal,
    ]
    async with engine.begin() as conn:
        for record in types:
            await conn.run_sync(record.__table__.create, checkfirst=True)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session
    finally:
        await engine.dispose()


def call(name="paint", at=MON, user=1, owner=10, **kw):
    when = datetime.fromisoformat(at)
    return ModelUsageDetails(
        **{
            **dict(
                consumer_principal_id=owner,
                owner_principal_id=99,
                model_name=name,
                user_id=user,
                completed_at=when,
                completed=True,
                status_code=200,
                prompt_token_count=1000,
                prompt_cached_token_count=400,
                completion_token_count=500,
                operation=OperationEnum.IMAGE_GENERATION,
                date=when.date(),
                request_count=1,
                media_count=3,
            ),
            **kw,
        }
    )


def price(meter, price, target="*", **kw):
    return PricingRate(
        meter_type=meter,
        unit_price=D(price),
        effective_from=START,
        target_key=target,
        currency=kw.pop("currency", "CNY"),
        **kw,
    )


def plan(first="2027-01", owner=10, last=None):
    item = ContractItem(**term(REQUEST, "0.5", included_units=2, peak=PEAK))
    return BillingPlan(
        owner_principal_id=owner,
        name="Two included",
        first_month=first,
        last_month=last,
        enabled=True,
        monthly_fee=D(39),
        currency="CNY",
        items=[item.model_dump(mode="json")],
    )


async def lines(s):
    return (await s.exec(select(BillingLineItem).order_by(BillingLineItem.id))).all()


@pytest.mark.asyncio
async def test_shared_quota_late_delivery_and_draft_refresh(ledger):
    s = ledger
    s.add_all(
        [
            plan(),
            call(user=2),
            call(user=3, at="2027-01-04T18:05:00+08:00"),
            call(owner=11),
            call(status_code=400),
            call(completed=False),
        ]
    )
    assert await settle_usage(s, NOW) == 3
    invoice = await generate_monthly_invoice(
        s, owner_principal_id=10, billing_period="2027-01", currency="CNY"
    )
    assert invoice.total_amount == 39
    s.add(call(user=1, at="2027-01-04T09:00:00+08:00"))
    assert await settle_usage(s, NOW) == 1
    assert invoice.total_amount == 44
    assert await settle_usage(s, NOW) == 0
    rows = await lines(s)
    assert [(r.user_id, r.amount, r.included_quantity) for r in rows] == [
        (None, 39, 0),
        (2, 0, 1),
        (3, 5, 0),
        (1, 0, 1),
    ]
    assert all(r.invoice_id == invoice.id for r in rows)
    invoice.status = "issued"
    s.add(call(user=4))
    assert await settle_usage(s, NOW) == 0
    assert invoice.total_amount == 44


@pytest.mark.asyncio
async def test_idle_subscription_recovers_only_missing_unissued_months(ledger):
    ledger.add(plan(first="2026-12", last="2027-04"))
    assert await settle_usage(ledger, datetime(2026, 12, 12)) == 1
    locked = await generate_monthly_invoice(
        ledger, owner_principal_id=10, billing_period="2027-01", currency="CNY"
    )
    locked.status = "issued"
    draft = await generate_monthly_invoice(
        ledger, owner_principal_id=10, billing_period="2027-02", currency="CNY"
    )
    assert locked.total_amount == draft.total_amount == 0
    # No worker runs from December through April. A second recovery or a
    # later pass after expiry must not post the same subscription twice.
    assert await settle_usage(ledger, datetime(2027, 5, 15)) == 3
    assert await settle_usage(ledger, datetime(2027, 5, 16)) == 0
    assert await settle_usage(ledger, datetime(2027, 6, 1)) == 0
    rows = await lines(ledger)
    assert [(r.billing_date, r.amount) for r in rows] == [
        (date(2026, 12, 1), 39),
        (date(2027, 2, 1), 39),
        (date(2027, 3, 1), 39),
        (date(2027, 4, 1), 39),
    ]
    assert locked.total_amount == 0
    assert draft.total_amount == 39


@pytest.mark.asyncio
async def test_idle_subscription_renews_once_and_expires(ledger):
    ledger.add(plan(last="2027-02"))
    assert await settle_usage(ledger, datetime(2027, 1, 31, 15, 59)) == 1
    assert await settle_usage(ledger, datetime(2027, 1, 31, 16, 0)) == 1
    assert await settle_usage(ledger, datetime(2027, 2, 28, 16, 0)) == 0
    rows = await lines(ledger)
    assert all(r.meter_type == FIXED_FEE and r.amount == 39 for r in rows)
    assert [r.billing_date for r in rows] == [date(2027, 1, 1), date(2027, 2, 1)]


@pytest.mark.asyncio
async def test_ledger_currencies_failed_calls_and_actual_outputs(ledger):
    ledger.add_all(
        [
            price(REQUEST, 1, "chat", currency="USD"),
            price("media_image", "0.4", "paint"),
            call("chat"),
            call("paint"),
            call("paint", status_code=500),
            call("chat", completed=False),
            call("chat", status_code=403),
        ]
    )
    assert await settle_usage(ledger, NOW) == 2
    assert await settle_usage(ledger, NOW) == 0
    assert (
        await auto_generate_previous_month_invoices(
            ledger, now=datetime(2027, 1, 31, 16)
        )
        == 2
    )
    rows = (await ledger.exec(select(BillingInvoice))).all()
    assert {r.currency: r.total_amount for r in rows} == {"USD": 1, "CNY": D("1.2")}
    assert (
        await auto_generate_previous_month_invoices(ledger, now=datetime(2027, 2, 1))
        == 0
    )


@pytest.mark.asyncio
async def test_historical_aggregate_is_never_rated_twice(ledger):
    data = dict(
        user_id=1,
        consumer_principal_id=10,
        owner_principal_id=99,
        model_name="chat",
        date=date(2027, 1, 4),
        operation=OperationEnum.COMPLETION,
        prompt_token_count=1000,
        prompt_cached_token_count=400,
        completion_token_count=500,
        request_count=1,
    )
    for row in token_terms():
        ledger.add(PricingRate(effective_from=START, **row))
    ledger.add(ModelUsage(**data))
    assert await settle_usage(ledger, NOW) == 3
    ledger.add(call("chat", operation=OperationEnum.COMPLETION))
    assert await settle_usage(ledger, NOW) == 0
    assert sum(i.amount for i in await lines(ledger)) == D("1.7")


@pytest.mark.asyncio
async def test_ledger_compute_cards_machine_and_cpu(ledger):
    ledger.add_all(
        [price(CARD, 3, unit_scale=3600), price(MACHINE, 8, "vm", unit_scale=3600)]
    )
    for i, (sku, kind, count) in enumerate(
        [
            ("cards", "gpu_instance", 4),
            ("vm", "gpu_instance", 4),
            ("vm", "cpu_instance", 0),
            ("cards", "cpu_instance", 1),
            ("vm", "gpu_instance", 1),
        ],
        1,
    ):
        ledger.add(
            MeteredUsage(
                owner_principal_id=10,
                consumer_principal_id=10,
                meter_key=METER_INSTANCE_UPTIME,
                resource_type=kind,
                resource_id=i,
                resource_name=f"vm-{i}",
                sku=sku,
                sku_count=D(count),
                bucket_start=NOW,
                quantity=1800,
                unit="seconds",
                sealed_at=NOW if i != 5 else None,
            )
        )
    assert await settle_usage(ledger, NOW) == 3
    assert await settle_usage(ledger, NOW) == 0
    rows = await lines(ledger)
    assert [(r.meter_type, r.amount) for r in rows] == [
        (CARD, 6),
        (MACHINE, 4),
        (MACHINE, 4),
    ]


@pytest_asyncio.fixture
async def client_ctx(ledger):
    app = FastAPI()
    exceptions.register_handlers(app)
    app.include_router(routes.router, prefix="/billing")
    ctx = SimpleNamespace(
        user=SimpleNamespace(id=23, kind=PrincipalType.USER),
        is_platform_admin=True,
        current_principal_id=10,
        org_role=OrgRole.OWNER,
    )
    for n in (10, 11):
        ledger.add(Principal(id=n, name=f"org-{n}", kind=PrincipalType.ORG))
    await ledger.commit()
    app.dependency_overrides[get_session] = lambda: ledger
    app.dependency_overrides[get_tenant_context] = lambda: ctx
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test/billing/"
    ) as client:
        yield client, ctx


def subscription(**kw):
    return dict(
        owner_principal_id=10,
        first_month=current_month(),
        name="Basic",
        monthly_fee="39",
        items=[term(REQUEST, "0.5", included_units=10)],
        **kw,
    )


@pytest.mark.asyncio
async def test_scope_guards_lifecycle_and_activation(client_ctx, ledger):
    client, ctx = client_ctx
    draft = await client.post("plans", json=subscription())
    assert draft.status_code == 201, draft.text
    assert not draft.json()["enabled"]
    assert not await lines(ledger)
    url = "plans/" + str(draft.json()["id"])
    ctx.current_principal_id = 11
    assert (await client.post(url + "/activate")).status_code == 403
    assert (await client.get("plans")).json() == []
    ctx.current_principal_id = 10
    assert (await client.post(url + "/activate")).status_code == 200
    assert (await client.post(url + "/activate")).status_code == 409
    assert (
        await client.post("plans", json=subscription(enabled=True))
    ).status_code == 409
    assert (await client.delete(url)).status_code == 409
    assert (
        await client.put(url + "/end", json=dict(last_month=current_month()))
    ).status_code == 200
    assert [r.amount for r in await lines(ledger)] == [39]
    ctx.is_platform_admin = False
    assert len((await client.get("plans")).json()) == 1
    assert (await client.post("plans", json=subscription())).status_code == 403
    ctx.org_role = OrgRole.MEMBER
    assert (await client.get("plans")).status_code == 403
    assert (await client.get("invoices")).status_code == 403
    assert (await client.get("budgets")).status_code == 403
    response = await client.post(
        "preview", json=dict(items=[term(REQUEST, 1)], events=[fact()])
    )
    assert response.status_code == 200 and D(response.json()["total_amount"]) == 1
    assert [r.amount for r in await lines(ledger)] == [39]


@pytest.mark.asyncio
async def test_plan_isolation_across_organizations_and_roles(client_ctx, ledger):
    client, ctx = client_ctx
    first = (await client.post("plans", json=subscription())).json()
    ctx.current_principal_id = 11
    second = dict(subscription(), owner_principal_id=11, name="Second")
    assert (await client.post("plans", json=subscription())).status_code == 403
    assert (await client.post("plans", json=second)).status_code == 201
    path = f"plans/{first['id']}"
    assert (await client.delete(path)).status_code == 403
    assert (
        await client.put(path + "/end", json={"last_month": current_month()})
    ).status_code == 403
    assert (await client.post(path + "/activate")).status_code == 403
    assert [p["name"] for p in (await client.get("plans")).json()] == ["Second"]
    ctx.current_principal_id = None
    assert {p["owner_principal_id"] for p in (await client.get("plans")).json()} == {
        10,
        11,
    }
    assert (await client.post(path + "/activate")).status_code == 200
    ctx.current_principal_id = 11
    ctx.is_platform_admin = False
    # Owner 11 cannot read the enabled plan of org 10 or its own unpublished draft.
    assert (await client.get("plans")).json() == []
    assert (await client.delete(path)).status_code == 403
    ctx.current_principal_id = 10
    visible = (await client.get("plans")).json()
    assert [p["id"] for p in visible] == [first["id"]]
    assert (await client.post(path + "/activate")).status_code == 403
    ctx.current_is_personal_scope = True
    assert (await client.get("plans")).status_code == 403
    ctx.current_is_personal_scope = False
    ctx.org_role = OrgRole.MEMBER
    assert (await client.get("plans")).status_code == 403
    assert [(r.owner_principal_id, r.amount) for r in await lines(ledger)] == [(10, 39)]


@pytest.mark.asyncio
async def test_price_conflicts_at_the_same_scope(client_ctx):
    client, ctx = client_ctx
    data = dict(
        **term(REQUEST, "0.1"),
        target_key="paint",
        scope_type="organization",
        scope_id=10,
        effective_from=MON,
        currency="CNY",
        peak=PEAK,
    )
    saved = await client.post("rates", json=data)
    assert saved.status_code == 201, saved.text
    assert saved.json()["peak"]["start_hour"] == 18
    other = dict(data, meter_type="media_image")
    assert (await client.post("rates", json=other)).status_code == 409
    response = await client.post("rates", json=dict(other, enabled=False))
    assert response.status_code == 201
    path = "rates/" + str(response.json()["id"])
    assert (await client.put(path, json=dict(enabled=True))).status_code == 409
    await client.delete(path)
    ctx.current_principal_id = 11
    assert (await client.get("rates")).json() == []
    ctx.is_platform_admin = False
    assert (await client.post("rates", json=data)).status_code == 403


@pytest.mark.asyncio
async def test_billable_targets_match_the_admin_scope(client_ctx, ledger):
    client, ctx = client_ctx
    conn = await ledger.connection()
    for statement in [
        "CREATE TABLE models (name TEXT,owner_principal_id INTEGER,deleted_at TEXT)",
        "CREATE TABLE clusters (id INTEGER,name TEXT,owner_principal_id INTEGER,deleted_at TEXT)",
        "CREATE TABLE gpu_instance_types (name TEXT,snapshot TEXT,cluster_id INTEGER,deleted_at TEXT)",
        "INSERT INTO models VALUES ('first',10,NULL),('hide',11,NULL)",
        "INSERT INTO clusters VALUES (1,'one',10,NULL),(2,'two',11,NULL)",
        "INSERT INTO gpu_instance_types VALUES ('vm','sku1',1,NULL),('vm','sku2',2,NULL)",
    ]:
        await conn.exec_driver_sql(statement)
    assert {row['key'] for row in (await client.get('targets')).json()} == {
        'first',
        'sku1',
    }
    ctx.current_principal_id = None
    assert len((await client.get('targets')).json()) == 4
    ctx.is_platform_admin = False
    assert (await client.get('targets')).status_code == 403


def test_invalid_plan_and_org_price():
    with pytest.raises(ValidationError):
        PlanCreate(**subscription(last_month="2000-01"))
    with pytest.raises(ValidationError):
        PricingRateCreate(
            **term(CARD, 1), scope_type="organization", effective_from=MON
        )


def test_invoice_migration_reentrant_and_no_lossy_downgrade():
    module = import_module(
        "tokenflash.migrations.versions.2027_01_01_1700-d94a68ec40bf_time_of_use_billing"
    )
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        conn.exec_driver_sql("CREATE TABLE pricing_rates (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE billing_line_items (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO billing_line_items VALUES (1)")
        conn.exec_driver_sql(
            "CREATE TABLE billing_invoices (id INTEGER PRIMARY KEY, owner_principal_id INTEGER, "
            "billing_period TEXT, currency TEXT, CONSTRAINT uq_billing_invoices_org_period "
            "UNIQUE(owner_principal_id, billing_period))"
        )
        conn.exec_driver_sql(
            "INSERT INTO billing_invoices VALUES (1,10,'2027-01','USD')"
        )
        module.upgrade()
        module.upgrade()
        assert conn.exec_driver_sql(
            "SELECT time_band,included_quantity FROM billing_line_items"
        ).one() == ("standard", 0)
        conn.exec_driver_sql(
            "INSERT INTO billing_invoices VALUES (2,10,'2027-01','CNY')"
        )
        with pytest.raises(RuntimeError):
            module.downgrade()
        conn.exec_driver_sql("DELETE FROM billing_invoices WHERE id=2")
        module.downgrade()
        assert (
            conn.exec_driver_sql("SELECT currency FROM billing_invoices").scalar()
            == "USD"
        )
        assert not sa.inspect(conn).has_table("billing_plans")
    engine.dispose()


def test_fractional_prices_and_unknown_currency_are_never_zero_filled():
    from tokenflash.server.billing_fx import convert, INITIAL_RATES, total_value

    values = convert(D("0.00000001"), "KRW", INITIAL_RATES)
    assert D(values["CNY"]) > 0
    assert D(values["USD"]) > 0
    assert values["KRW"] == "0.00000001"
    assert convert(D("10.20"), "CAD", INITIAL_RATES) == {"CAD": "10.2"}
    a = BillingLineItem(currency="USD", amount=D("1"))
    b = BillingLineItem(currency="CNY", amount=D("2"))
    assert total_value([a]).amounts == {"USD": "1"}
    assert total_value([a, b]).amounts == {}
    assert total_value([a, b]).without_fx == 2


def sheet(version=1, usd="7"):
    return dict(
        expected_version=version,
        rates={"USD": usd, "JPY": "0.05", "KRW": "0.005", "EUR": "8"},
        note="January accounting rate",
    )


@pytest.mark.asyncio
async def test_append_only_fx_is_global_admin_only_and_rejects_stale_writes(client_ctx):
    client, ctx = client_ctx
    path = "exchange-rates"
    assert (await client.post(path, json=sheet())).status_code == 403
    ctx.is_platform_admin = False
    for role in [OrgRole.OWNER, OrgRole.MEMBER]:
        ctx.org_role = role
        current = (await client.get(path + "/current")).json()
        assert current["id"] == 1
        assert "note" not in current and "published_by" not in current
        assert (await client.post(path, json=sheet())).status_code == 403
        assert (await client.get(path)).status_code == 403
    ctx.is_platform_admin = True
    ctx.current_principal_id = None
    for v in ["0", "-1", "0.00000000000001", True, "1e22", "NaN", "inf", None]:
        assert (await client.post(path, json=sheet(usd=v))).status_code == 422
    for data in [
        dict(sheet(), note="  "),
        dict(sheet(), effective_at="2025-01-01"),
        dict(sheet(), rates={"USD": "7"}),
        dict(sheet(), rates={**sheet()["rates"], "CNY": "2"}),
    ]:
        assert (await client.post(path, json=data)).status_code == 422
    posted = await client.post(path, json=sheet())
    assert posted.status_code == 201, posted.text
    assert posted.json()["rates"]["CNY"] == "1"
    assert posted.json()["published_by"] == 23
    assert (await client.post(path, json=sheet(usd="8"))).status_code == 409
    assert (await client.post(path, json=sheet(2, "7.00000"))).status_code in {400, 422}
    assert (await client.delete(path + "/2")).status_code in {404, 405}
    assert [r["id"] for r in (await client.get(path)).json()] == [2, 1]


@pytest.mark.asyncio
async def test_historical_conversions_survive_changes_bills_exports_and_retries(
    client_ctx, ledger, monkeypatch
):
    import csv
    import io
    import zipfile

    client, ctx = client_ctx
    ctx.current_principal_id = None
    bounds = {"start_date": "2027-01-01", "end_date": "2027-01-31"}
    assert (await client.post("exchange-rates", json=sheet())).status_code == 201
    ledger.add_all([price(REQUEST, "56", "chat"), call("chat")])
    assert await settle_usage(ledger, NOW) == 1
    first = (await lines(ledger))[0]
    snapshot = first.fx_snapshot
    assert snapshot["amounts"] == {
        "USD": "8",
        "JPY": "1120",
        "CNY": "56",
        "KRW": "11200",
        "EUR": "7",
    }
    assert first.fx_version == 2
    invoice = await generate_monthly_invoice(
        ledger, owner_principal_id=10, billing_period="2027-01", currency="CNY"
    )
    assert invoice.fx_snapshot["amounts"]["USD"] == "8"
    assert (await client.post("exchange-rates", json=sheet(2, "8"))).status_code == 201
    # The measurement is older but this charge is posted after v3 becomes effective.
    ledger.add(call("chat", at="2027-01-03T15:00:00+08:00"))
    assert await settle_usage(ledger, NOW) == 1
    assert await settle_usage(ledger, NOW) == 0
    await ledger.commit()
    await ledger.refresh(first)
    assert first.fx_snapshot == snapshot and first.fx_version == 2
    assert invoice.total_amount == 112
    assert invoice.fx_snapshot["amounts"]["USD"] == "15"
    assert invoice.fx_snapshot["versions"] == [2, 3]
    summary = (await client.get("summary", params=bounds)).json()
    assert summary["fx_snapshot"] == invoice.fx_snapshot
    assert summary["fx_by_meter"][REQUEST]["amounts"]["USD"] == "15"
    assert summary["fx_by_currency"]["CNY"]["amounts"]["USD"] == "15"
    details = (await client.get("breakdown", params=bounds)).json()["items"]
    assert all(i["settled_at"] for i in details)
    assert sorted(i["fx_snapshot"]["amounts"]["USD"] for i in details) == ["7", "8"]
    report = (await client.get("report", params=bounds)).json()["items"]
    assert report[0]["fx_snapshot"]["amounts"]["USD"] == "15"
    doc = "invoices/" + str(invoice.id)
    # Move the test clock past January before issuing the January bill.
    monkeypatch.setattr("tokenflash.routes.billing.current_month", lambda: "2027-02")
    assert (await client.post(doc + "/issue")).status_code == 200
    before = await client.get(doc + "/export")
    assert (await client.post("exchange-rates", json=sheet(3, "10"))).status_code == 201
    assert (await client.post(doc + "/recalculate")).status_code == 409
    assert (await client.get(doc + "/export")).content == before.content

    def amounts(response):
        assert response.status_code == 200, response.text
        return [
            line["Amount USD"]
            for line in csv.DictReader(
                io.StringIO(response.content.decode("utf-8-sig"))
            )
        ]

    assert amounts(before) == ["8", "7"]
    assert amounts(await client.post("breakdown/export", json=bounds)) == ["8", "7"]
    assert amounts(
        await client.post("report/export", json={**bounds, "dimension": "model"})
    ) == ["15"]
    workbook = await client.get(doc + "/export?format=xlsx")
    with zipfile.ZipFile(io.BytesIO(workbook.content)) as z:
        assert b"Amount JPY" in z.read("xl/sharedStrings.xml")
    assert (await client.get("invoices")).json()["items"][0][
        "fx_snapshot"
    ] == invoice.fx_snapshot
    assert (await client.get("summary", params=bounds)).json() == summary


@pytest.mark.asyncio
async def test_published_version_fences_old_plan_allowances(client_ctx, ledger):
    client, ctx = client_ctx
    ctx.current_principal_id = None
    ledger.add_all([plan(), call(user=1), call(user=2, at="2027-01-04T19:00:00+08:00")])
    assert await settle_usage(ledger, NOW) == 3
    previous = [
        (r.id, r.amount, r.included_quantity, r.fx_snapshot)
        for r in await lines(ledger)
    ]
    assert (await client.post("exchange-rates", json=sheet())).status_code == 201
    ledger.add(call(user=3, at="2027-01-04T12:00:00+08:00"))
    assert await settle_usage(ledger, NOW) == 1
    await ledger.commit()
    ledger.expire_all()
    rows = await lines(ledger)
    assert [
        (r.id, r.amount, r.included_quantity, r.fx_snapshot) for r in rows[:-1]
    ] == previous
    assert rows[-1].amount == D("0.5")
    assert rows[-1].fx_version == 2
    assert sum(i.included_quantity for i in rows) == 2


@pytest.mark.asyncio
async def test_compute_preview_tracks_placement_currency_and_scope(client_ctx, ledger):
    client, ctx = client_ctx
    ctx.accessible_cluster_ids = set()
    conn = await ledger.connection()
    for sql in [
        "CREATE TABLE clusters (id INTEGER,owner_principal_id INTEGER,deleted_at TEXT)",
        "CREATE TABLE gpu_instance_types (name TEXT,snapshot TEXT,cluster_id INTEGER,deleted_at TEXT)",
        "INSERT INTO clusters VALUES (1,10,NULL),(2,11,NULL),(3,10,NULL)",
        "INSERT INTO gpu_instance_types VALUES ('h20','sku1',1,NULL),('h20','sku2',2,NULL),('h20','sku3',3,NULL)",
    ]:
        await conn.exec_driver_sql(sql)
    rates = [
        price(MACHINE, '46.125', unit_scale=3600),
        price(CARD, '2.59', 'sku1', unit_scale=3600, currency='USD'),
        price(CARD, '2.59', 'sku3', unit_scale=3600, currency='USD'),
        price(
            MACHINE,
            '211',
            'sku1',
            unit_scale=86400,
            scope_type="organization",
            scope_id=11,
            owner_principal_id=11,
        ),
    ]
    for rate in rates:
        rate.effective_from = datetime(2020, 1, 1)
    ledger.add_all(rates)
    await ledger.commit()

    async def check(*items, **options):
        res = await client.post(
            "rates/compute-preview", json={"items": list(items), **options}
        )
        if res.status_code == 200:
            assert 'no-store' in res.headers['cache-control']
        return res

    gpu = dict(name="h20", clusters=[1], accelerated=True)
    cpu = dict(gpu, accelerated=False)
    both = dict(gpu, clusters=[1, 2])
    same = dict(gpu, clusters=[1, 3])
    other = dict(gpu, clusters=[2])
    one, two, three, four, five = (await check(gpu, cpu, both, same, other)).json()
    assert one == four
    assert (
        one['meter_type'] == CARD
        and D(one['unit_price']) == D('2.59')
        and one['currency'] == 'USD'
    )
    assert not one['is_overage'] and D(one['unit_scale']) == 3600
    assert two['meter_type'] == MACHINE and D(two['unit_price']) == D('46.125')
    assert three is None and five is None
    assert (await check(gpu, owner_principal_id=11)).status_code == 403
    ctx.current_principal_id = None
    assert (await check(gpu)).json() == [None]
    as_org = (await check(gpu, owner_principal_id=11)).json()[0]
    assert as_org['meter_type'] == MACHINE and D(as_org['unit_price']) == D(211)
    assert D(as_org['unit_scale']) == 86400
    ctx.current_principal_id = 10
    ctx.is_platform_admin = False
    ctx.accessible_cluster_ids = {2}
    mixed, shared = (await check(both, other)).json()
    assert mixed is None and shared == two
    assert (await check(other, owner_principal_id=11)).status_code == 403
    assert (await check(dict(gpu, clusters=[]))).status_code in (400, 422)
    contract = plan(first=current_month())
    item = ContractItem(
        **term(CARD, '1.05', target_key="sku1", unit_scale=3600, included_units=10)
    )
    contract.items = [item.model_dump(mode='json')]
    ledger.add(contract)
    await ledger.commit()
    covered = (await check(gpu)).json()[0]
    assert covered['is_overage'] and D(covered['unit_price']) == D('1.05')
    ctx.org_role = OrgRole.MEMBER
    assert (await check(gpu, cpu)).json() == [None, two]
    ctx.accessible_cluster_ids = set()
    assert (await check(other)).json() == [None]
    assert (await check(gpu, owner_principal_id=11)).status_code == 403
    ctx.user.kind = PrincipalType.SYSTEM
    assert (await check(gpu)).status_code == 403
    ctx.is_platform_admin = True
    ctx.current_principal_id = None
    assert (await check(gpu, owner_principal_id=10)).status_code == 403
    assert await lines(ledger) == []
