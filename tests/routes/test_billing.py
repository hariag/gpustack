"""Unit and route tests for Decimal billing rating, invoices, budgets, and export."""

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.routes import billing as billing_routes
from tokenflash.schemas.alerts import AlertEvent, AlertRule
from tokenflash.schemas.billing_fx import BillingExchangeRate
from tokenflash.schemas.billing import (
    BillingPlan,
    BillingBudget,
    BillingInvoice,
    BillingLineItem,
    CostCenter,
    CostCenterAssignment,
    MeterTypeEnum,
    PricingRate,
    PricingScopeEnum,
)
from tokenflash.schemas.metered_usage import METER_INSTANCE_UPTIME, MeteredUsage
from tokenflash.schemas.model_usage import ModelUsage, OperationEnum
from tokenflash.schemas.model_usage_details import ModelUsageDetails
from tokenflash.schemas.principals import OrgRole
from tokenflash.server.billing_engine import (
    evaluate_budgets,
    generate_monthly_invoice,
    rate_metered_usage_rows,
    rate_model_usage_rows,
    resolve_effective_rate,
)
from tokenflash.server.deps import get_admin_user, get_session, get_tenant_context


async def _make_session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        CostCenter.__table__,
        CostCenterAssignment.__table__,
        PricingRate.__table__,
        BillingExchangeRate.__table__,
        BillingLineItem.__table__,
        BillingInvoice.__table__,
        BillingBudget.__table__,
        MeteredUsage.__table__,
        ModelUsage.__table__,
        ModelUsageDetails.__table__,
        BillingPlan.__table__,
        AlertRule.__table__,
        AlertEvent.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sc: [t.create(sc, checkfirst=True) for t in tables])
    return engine, sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def test_resolve_effective_rate_precedence():
    t0 = datetime(2026, 1, 1)
    t_mid = datetime(2026, 6, 1)
    rates = [
        PricingRate(
            scope_type=PricingScopeEnum.PLATFORM.value,
            scope_id=0,
            meter_type=MeterTypeEnum.TOKEN_PROMPT.value,
            target_key="*",
            unit_scale=Decimal("1000000"),
            unit_price=Decimal("2.00"),
            effective_from=t0,
        ),
        PricingRate(
            scope_type=PricingScopeEnum.PLATFORM.value,
            scope_id=0,
            meter_type=MeterTypeEnum.TOKEN_PROMPT.value,
            target_key="gpt-4",
            unit_scale=Decimal("1000000"),
            unit_price=Decimal("5.00"),
            effective_from=t0,
        ),
        PricingRate(
            scope_type=PricingScopeEnum.ORGANIZATION.value,
            scope_id=7,
            meter_type=MeterTypeEnum.TOKEN_PROMPT.value,
            target_key="*",
            unit_scale=Decimal("1000000"),
            unit_price=Decimal("1.50"),
            effective_from=t0,
        ),
    ]
    # Org wildcard beats platform exact.
    assert resolve_effective_rate(
        rates,
        meter_type=MeterTypeEnum.TOKEN_PROMPT.value,
        target_key="gpt-4",
        at_time=t_mid,
        org_id=7,
    ).unit_price == Decimal("1.50")
    # Other org gets platform exact.
    assert resolve_effective_rate(
        rates,
        meter_type=MeterTypeEnum.TOKEN_PROMPT.value,
        target_key="gpt-4",
        at_time=t_mid,
        org_id=8,
    ).unit_price == Decimal("5.00")


@pytest.mark.asyncio
async def test_billing_rating_invoice_budget_and_export():
    engine, factory = await _make_session_factory()
    try:
        async with factory() as session:
            eff = datetime(2026, 1, 1)
            session.add_all(
                [
                    PricingRate(
                        meter_type=MeterTypeEnum.GPU_INSTANCE_SKU.value,
                        target_key="*",
                        unit_scale=Decimal("3600"),
                        unit_price=Decimal("4.00"),
                        effective_from=eff,
                    ),
                    PricingRate(
                        meter_type=MeterTypeEnum.TOKEN_PROMPT.value,
                        target_key="*",
                        unit_scale=Decimal("1000"),
                        unit_price=Decimal("1.00"),
                        effective_from=eff,
                    ),
                    PricingRate(
                        meter_type=MeterTypeEnum.TOKEN_CACHED_PROMPT.value,
                        target_key="*",
                        unit_scale=Decimal("1000"),
                        unit_price=Decimal("0.25"),
                        effective_from=eff,
                    ),
                    PricingRate(
                        meter_type=MeterTypeEnum.TOKEN_COMPLETION.value,
                        target_key="*",
                        unit_scale=Decimal("1000"),
                        unit_price=Decimal("2.00"),
                        effective_from=eff,
                    ),
                    # Sealed bucket: 1800s * 0.5 card = 0.25 GPU-hour -> $1.00
                    MeteredUsage(
                        consumer_principal_id=10,
                        owner_principal_id=10,
                        meter_key=METER_INSTANCE_UPTIME,
                        resource_type="gpu_instance",
                        resource_id=1,
                        resource_name="inst-1",
                        sku="sha1:abc",
                        sku_count=Decimal("0.5"),
                        bucket_start=datetime(2026, 11, 5, 10, 0),
                        quantity=1800,
                        unit="seconds",
                        sealed_at=datetime(2026, 11, 5, 12, 0),
                    ),
                    # Unsealed bucket must be skipped.
                    MeteredUsage(
                        consumer_principal_id=10,
                        owner_principal_id=10,
                        meter_key=METER_INSTANCE_UPTIME,
                        resource_type="gpu_instance",
                        resource_id=2,
                        resource_name="inst-2",
                        sku="sha1:abc",
                        sku_count=Decimal("1"),
                        bucket_start=datetime(2026, 11, 5, 11, 0),
                        quantity=3600,
                        unit="seconds",
                        sealed_at=None,
                    ),
                    # 1000 prompt (400 cached, 600 uncached) + 500 completion
                    # Cost = 0.60 + 0.10 + 1.00 = 1.70
                    ModelUsage(
                        consumer_principal_id=10,
                        owner_principal_id=10,
                        user_id=3,
                        model_name="qwen",
                        date=date(2026, 11, 5),
                        prompt_token_count=1000,
                        prompt_cached_token_count=400,
                        completion_token_count=500,
                        request_count=1,
                        operation=OperationEnum.CHAT_COMPLETION,
                    ),
                    BillingBudget(
                        owner_principal_id=10,
                        name="Monthly Cap",
                        monthly_limit=Decimal("3.00"),
                        warn_threshold_pct=80,
                        critical_threshold_pct=95,
                    ),
                ]
            )
            await session.commit()

            assert await rate_metered_usage_rows(session) == 1
            assert await rate_model_usage_rows(session, today=date(2026, 11, 6)) == 3
            await session.commit()

            # Re-rating sealed/frozen rows is idempotent.
            assert await rate_metered_usage_rows(session) == 0

            inv = await generate_monthly_invoice(
                session, owner_principal_id=10, billing_period="2026-11"
            )
            assert Decimal(str(inv.total_amount)) == Decimal("2.70000000")
            assert inv.line_item_count == 4

            fired = await evaluate_budgets(session, period="2026-11")
            assert fired == 1
            await session.commit()

        from tokenflash.api import exceptions

        app = FastAPI()
        exceptions.register_handlers(app)
        app.include_router(billing_routes.router, prefix="/v2/billing")

        async def _override_session():
            async with factory() as s:
                yield s

        admin = SimpleNamespace(id=1, is_admin=True)
        ctx = SimpleNamespace(
            is_platform_admin=True,
            org_role=OrgRole.OWNER,
            current_principal_id=10,
            user=admin,
        )
        app.dependency_overrides[get_session] = _override_session
        app.dependency_overrides[get_tenant_context] = lambda: ctx
        app.dependency_overrides[get_admin_user] = lambda: admin

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            summary = await client.get(
                "/v2/billing/summary?start_date=2026-11-01&end_date=2026-11-30"
            )
            assert summary.status_code == 200
            assert Decimal(summary.json()["total_amount"]) == Decimal("2.70000000")

            est = await client.post(
                "/v2/billing/breakdown/export/estimate", json={"format": "csv"}
            )
            assert est.status_code == 200
            assert est.json()["estimated_rows"] == 4

            csv_resp = await client.post(
                "/v2/billing/breakdown/export", json={"format": "csv"}
            )
            assert csv_resp.status_code == 200
            assert "gpu_instance_sku" in csv_resp.text

            xlsx_resp = await client.post(
                "/v2/billing/breakdown/export", json={"format": "xlsx"}
            )
            assert xlsx_resp.status_code == 200
            assert xlsx_resp.content[:2] == b"PK"

            invs = await client.get("/v2/billing/invoices")
            inv_id = invs.json()["items"][0]["id"]
            issued = await client.post(f"/v2/billing/invoices/{inv_id}/issue")
            assert issued.status_code == 200
            assert issued.json()["status"] == "issued"
            recalc = await client.post(f"/v2/billing/invoices/{inv_id}/recalculate")
            assert recalc.status_code == 409

            # Cost center and assignment soft-delete resurrection on re-create.
            cc1 = await client.post(
                "/v2/billing/cost-centers",
                json={"owner_principal_id": 10, "code": "ENG", "name": "Eng v1"},
            )
            assert cc1.status_code == 201
            cc_id = cc1.json()["id"]
            a1 = await client.post(
                f"/v2/billing/cost-centers/{cc_id}/assignments",
                json={"scope_type": "model", "target_ref": "qwen"},
            )
            assert a1.status_code == 201
            aid = a1.json()["id"]
            assert (
                await client.delete(
                    f"/v2/billing/cost-centers/{cc_id}/assignments/{aid}"
                )
            ).status_code == 204
            assert (
                await client.delete(f"/v2/billing/cost-centers/{cc_id}")
            ).status_code == 204

            cc2 = await client.post(
                "/v2/billing/cost-centers",
                json={"owner_principal_id": 10, "code": "ENG", "name": "Eng v2"},
            )
            assert cc2.status_code == 201
            assert cc2.json()["id"] == cc_id
            assert cc2.json()["name"] == "Eng v2"
            a2 = await client.post(
                f"/v2/billing/cost-centers/{cc_id}/assignments",
                json={"scope_type": "model", "target_ref": "qwen"},
            )
            assert a2.status_code == 201
            assert a2.json()["id"] == aid
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_cost_center_ownership_and_lifecycle():
    from tokenflash.server.billing_settlement import RatingBatch

    engine, factory = await _make_session_factory()
    try:
        from tokenflash.api import exceptions

        app = FastAPI()
        exceptions.register_handlers(app)
        app.include_router(billing_routes.router, prefix="/v2/billing")

        async def _override_session():
            async with factory() as s:
                yield s

        admin = SimpleNamespace(id=1, is_admin=True)
        ctx = SimpleNamespace(
            is_platform_admin=True,
            org_role=OrgRole.OWNER,
            current_principal_id=10,
            user=admin,
        )
        app.dependency_overrides[get_session] = _override_session
        app.dependency_overrides[get_tenant_context] = lambda: ctx
        app.dependency_overrides[get_admin_user] = lambda: admin

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            centers = "/v2/billing/cost-centers"
            budgets = "/v2/billing/budgets"
            definition = {"name": "Training", "code": "TR"}
            center = (await client.post(centers, json=definition)).json()
            path = f"{centers}/{center['id']}"
            mapping = {"scope_type": "model", "target_ref": "training-01"}
            rule = await client.post(f"{path}/assignments", json=mapping)
            assert rule.status_code == 201
            form = {
                "name": "Monthly",
                "monthly_limit": "100",
                "currency": "CNY",
                "cost_center_id": center["id"],
            }

            async def assigned_targets():
                async with factory() as session:
                    rates = [
                        PricingRate(
                            meter_type=MeterTypeEnum.MODEL_REQUEST.value,
                            scope_type=PricingScopeEnum.PLATFORM.value,
                            scope_id=0,
                            target_key="*",
                            unit_price=1,
                            unit_scale=1,
                            effective_from=datetime(2026, 1, 1),
                        )
                    ]
                    batch = await RatingBatch.load(session, rates)
                    return [v.target_ref for v in batch.assignments]

            # A legacy corrupt assignment must never cross the organization boundary.
            async with factory() as session:
                session.add(
                    CostCenterAssignment(
                        owner_principal_id=20,
                        cost_center_id=center["id"],
                        scope_type="model",
                        target_ref="wrong-org",
                    )
                )
                await session.commit()
            assert await assigned_targets() == ["training-01"]
            ctx.current_principal_id = 20
            assert (await client.post(budgets, json=form)).status_code == 422
            ctx.current_principal_id = 10
            assert (await client.put(path, json={"enabled": False})).status_code == 200
            assert await assigned_targets() == []
            assert (await client.post(budgets, json=form)).status_code == 422
            assert (await client.put(path, json={"enabled": True})).status_code == 200
            assert await assigned_targets() == ["training-01"]

            for values in (
                {"monthly_limit": "0.000000001"},
                {"currency": "?"},
                {"name": " "},
            ):
                assert (
                    await client.post(budgets, json={**form, **values})
                ).status_code == 422
            budget = await client.post(budgets, json=form)
            assert budget.status_code == 201
            budget_path = f"{budgets}/{budget.json()['id']}"
            assert (
                await client.put(budget_path, json={"critical_threshold_pct": 75})
            ).status_code == 422
            assert (await client.delete(path)).status_code == 409
            assert (await client.delete(budget_path)).status_code == 204
            assert (await client.delete(path)).status_code == 204
            assert (await client.post(budgets, json=form)).status_code == 422
            assert await assigned_targets() == []
            assert (await client.post(centers, json=definition)).status_code == 201
            assert (await client.get(f"{path}/assignments")).json() == []
            assert await assigned_targets() == []
            assert (
                await client.post(f"{path}/assignments", json=mapping)
            ).status_code == 201
            assert await assigned_targets() == ["training-01"]
    finally:
        await engine.dispose()
