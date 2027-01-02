"""Tests for TokenFlash Enterprise official-page parity items (G1-G7)."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.api import exceptions
from tokenflash.routes import api_keys as api_key_routes
from tokenflash.routes import billing as billing_routes
from tokenflash.routes import rate_limits as rate_limit_routes
from tokenflash.routes import system_ha as system_ha_routes
from tokenflash.schemas.billing_fx import BillingExchangeRate
from tokenflash.schemas.billing import (
    BillingPlan,
    BillingInvoice,
    BillingLineItem,
    CostCenter,
    CostCenterAssignment,
    MeterTypeEnum,
    PricingRate,
)
from tokenflash.schemas.branding import BrandingConfig
from tokenflash.schemas.ha import HALease, ServerReplica
from tokenflash.schemas.model_usage import ModelUsage, OperationEnum
from tokenflash.schemas.model_usage_details import ModelUsageDetails
from tokenflash.schemas.principals import OrgRole, PrincipalType
from tokenflash.schemas.rate_limits import RateLimitPolicy
from tokenflash.server.billing_engine import (
    rate_model_usage_rows,
    resolve_cost_center_id,
)
from tokenflash.server.deps import get_session, get_tenant_context
from tokenflash.server.rate_limit_service import (
    check_rate_limit,
    invalidate_rate_limit_cache,
    record_token_usage_for_rate_limits,
    refresh_rate_limit_cache,
    reset_local_rate_limiter,
)
from tokenflash.topology.resource_graph import build_resource_topology_graph


@pytest.mark.asyncio
async def test_g1_api_key_rotate_preserves_id_and_updates_both_verifiers():
    api_key = SimpleNamespace(
        id=42,
        name="prod-key",
        description="desc",
        user_id=10,
        user=SimpleNamespace(id=10, name="alice"),
        owner_principal_id=1,
        access_key="ak1234567890abcd",
        hashed_secret_key="old-hash",
        secret_key_digest="old-digest",
        is_custom=False,
        expires_at=None,
        allowed_model_names=None,
        scope=["inference"],
        request_priority_class_id=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    updated_payload = {}

    async def _fake_update(api_key, source):
        updated_payload.update(source)
        for k, v in source.items():
            setattr(api_key, k, v)
        return api_key

    app = FastAPI()
    exceptions.register_handlers(app)
    app.include_router(api_key_routes.router, prefix="/v2/api-keys")
    ctx = SimpleNamespace(
        is_platform_admin=False,
        org_role=OrgRole.OWNER,
        current_principal_id=1,
        user=SimpleNamespace(id=10, is_admin=False, kind=PrincipalType.USER),
    )
    app.dependency_overrides[get_session] = lambda: object()
    app.dependency_overrides[get_tenant_context] = lambda: ctx

    with (
        patch.object(
            api_key_routes.ApiKey, "one_by_id", new=AsyncMock(return_value=api_key)
        ),
        patch.object(api_key_routes, "APIKeyService") as svc_cls,
        patch.object(
            api_key_routes, "new_secret_key_digest", return_value="sha256$new"
        ),
    ):
        svc_cls.return_value.update = AsyncMock(side_effect=_fake_update)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v2/api-keys/42/rotate", json={"expires_in": 3600}
            )
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == 42
    assert body["value"].startswith("tokenflash_ak1234567890abcd_")
    assert updated_payload["hashed_secret_key"] != "old-hash"
    assert updated_payload["secret_key_digest"] == "sha256$new"
    assert updated_payload["expires_at"] is not None

    # Custom key rotation is rejected with 422.
    api_key.is_custom = True
    with patch.object(
        api_key_routes.ApiKey, "one_by_id", new=AsyncMock(return_value=api_key)
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            bad = await client.post("/v2/api-keys/42/rotate")
    assert bad.status_code == 422

    # Foreign tenant receives 404.
    api_key.is_custom = False
    api_key.owner_principal_id = 999
    api_key.user_id = 999
    with patch.object(
        api_key_routes.ApiKey, "one_by_id", new=AsyncMock(return_value=api_key)
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            foreign = await client.post("/v2/api-keys/42/rotate")
    assert foreign.status_code == 404


@pytest.mark.asyncio
async def test_g2_g3_tpm_custom_window_and_gateway_spec():
    reset_local_rate_limiter()
    invalidate_rate_limit_cache()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda sc: RateLimitPolicy.__table__.create(sc))
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            session.add(
                RateLimitPolicy(
                    owner_principal_id=1,
                    scope_type="api_key",
                    scope_id=77,
                    rpm=100,
                    tpm=50,
                    window_seconds=120,
                )
            )
            await session.commit()
            await refresh_rate_limit_cache(session)

        assert record_token_usage_for_rate_limits(tokens=45, api_key_id=77) == 1
        d_ok = await check_rate_limit(api_key_id=77, estimated_tokens=0)
        assert d_ok.allowed is True
        assert d_ok.headers()["X-RateLimit-Limit-Tokens"] == "50"
        assert d_ok.headers()["X-RateLimit-Remaining-Tokens"] == "5"

        d_block = await check_rate_limit(api_key_id=77, estimated_tokens=10)
        assert d_block.allowed is False
        assert d_block.reason == "token_rate_limit_exceeded"
        assert d_block.headers()["X-RateLimit-Limit-Tokens"] == "50"

        app = FastAPI()
        exceptions.register_handlers(app)
        app.include_router(rate_limit_routes.router, prefix="/v2/rate-limits")

        async def _override():
            async with factory() as s:
                yield s

        admin = SimpleNamespace(
            user=SimpleNamespace(id=1, is_admin=True),
            is_platform_admin=True,
            current_principal_id=None,
            scoped_cluster_id=None,
        )
        app.dependency_overrides[get_session] = _override
        app.dependency_overrides[
            rate_limit_routes.PlatformAdminDep.__metadata__[0].dependency
        ] = lambda: admin
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            spec = await client.get("/v2/rate-limits/gateway-spec")
        assert spec.status_code == 200
        assert spec.json()["limit_by_header"] == "X-Mse-Consumer"
        assert spec.json()["limit_keys"][0]["limit_by_per_minute"] == 100
    finally:
        reset_local_rate_limiter()
        invalidate_rate_limit_cache()
        await engine.dispose()


def test_g4_topology_detects_overloaded_gpu_and_rich_metadata():
    clusters = [SimpleNamespace(id=1, name="c1", owner_principal_id=1)]
    workers = [
        SimpleNamespace(
            id=1,
            name="w1",
            ip="10.0.0.1",
            cluster_id=1,
            owner_principal_id=1,
            state="ready",
            status=SimpleNamespace(
                gpu_devices=[
                    SimpleNamespace(
                        index=0,
                        name="H100",
                        vendor="nvidia",
                        temperature=72.0,
                        power_used=450.0,
                        memory=SimpleNamespace(
                            total=80000, used=78000, allocated=78000
                        ),
                        core=SimpleNamespace(utilization_rate=97.0),
                    )
                ]
            ),
        )
    ]
    graph = build_resource_topology_graph(
        clusters=clusters, workers=workers, model_instances=[], models=[]
    )
    by_id = {n.id: n for n in graph.nodes}
    assert by_id["worker:1"].metadata["gpu_count"] == 1
    assert by_id["worker:1"].metadata["gpu_models"] == ["H100"]
    gpu_node = by_id["gpu:1:0"]
    assert gpu_node.health == "degraded"
    assert "memory_overloaded" in gpu_node.metadata["overload_reason"]
    assert "core_overloaded" in gpu_node.metadata["overload_reason"]
    assert gpu_node.metadata["memory_utilization_pct"] == 97.5
    assert gpu_node.metadata["core_utilization_pct"] == 97.0


@pytest.mark.asyncio
async def test_g5_g6_cost_center_assignment_api_key_billing_and_report():
    a_org = CostCenterAssignment(
        owner_principal_id=10,
        cost_center_id=1,
        scope_type="organization",
        target_ref="10",
    )
    a_model = CostCenterAssignment(
        owner_principal_id=10,
        cost_center_id=2,
        scope_type="model",
        target_ref="qwen",
    )
    a_user = CostCenterAssignment(
        owner_principal_id=10,
        cost_center_id=3,
        scope_type="user",
        target_ref="5",
    )
    a_key = CostCenterAssignment(
        owner_principal_id=10,
        cost_center_id=4,
        scope_type="api_key",
        target_ref="88",
    )
    assert (
        resolve_cost_center_id(
            [a_org, a_model, a_user, a_key],
            org_id=10,
            user_id=5,
            api_key_id=88,
            target_key="qwen",
        )
        == 4
    )
    assert (
        resolve_cost_center_id(
            [a_org, a_model, a_user],
            org_id=10,
            user_id=5,
            api_key_id=99,
            target_key="qwen",
        )
        == 3
    )

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        CostCenter.__table__,
        CostCenterAssignment.__table__,
        PricingRate.__table__,
        BillingExchangeRate.__table__,
        BillingLineItem.__table__,
        BillingInvoice.__table__,
        ModelUsage.__table__,
        ModelUsageDetails.__table__,
        BillingPlan.__table__,
    ]
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sc: [t.create(sc, checkfirst=True) for t in tables]
            )
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            cc = CostCenter(owner_principal_id=10, code="AI", name="AI Team")
            session.add(cc)
            await session.commit()
            await session.refresh(cc)
            session.add_all(
                [
                    CostCenterAssignment(
                        owner_principal_id=10,
                        cost_center_id=cc.id,
                        scope_type="api_key",
                        target_ref="88",
                    ),
                    PricingRate(
                        meter_type=MeterTypeEnum.TOKEN_PROMPT.value,
                        target_key="*",
                        unit_scale=Decimal("1000"),
                        unit_price=Decimal("2.00"),
                        effective_from=datetime(2026, 1, 1),
                    ),
                    ModelUsage(
                        consumer_principal_id=10,
                        owner_principal_id=10,
                        user_id=5,
                        api_key_id=88,
                        model_name="qwen",
                        date=date(2026, 12, 15),
                        prompt_token_count=1000,
                        completion_token_count=0,
                        request_count=1,
                        operation=OperationEnum.CHAT_COMPLETION,
                    ),
                ]
            )
            await session.commit()
            assert await rate_model_usage_rows(session) == 1
            await session.commit()

        app = FastAPI()
        exceptions.register_handlers(app)
        app.include_router(billing_routes.router, prefix="/v2/billing")

        async def _override():
            async with factory() as s:
                yield s

        ctx = SimpleNamespace(
            is_platform_admin=True,
            org_role=OrgRole.OWNER,
            current_principal_id=10,
            user=SimpleNamespace(id=1, is_admin=True),
        )
        app.dependency_overrides[get_session] = _override
        app.dependency_overrides[get_tenant_context] = lambda: ctx
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            rep = await client.get(
                "/v2/billing/report?dimension=api_key&start_date=2026-12-01&end_date=2026-12-31"
            )
            assert rep.status_code == 200
            assert rep.json()["items"][0]["dimension_key"] == "88"
            assert Decimal(rep.json()["items"][0]["amount"]) == Decimal("2.00000000")

            rep_cc = await client.get(
                "/v2/billing/report?dimension=cost_center&start_date=2026-12-01&end_date=2026-12-31"
            )
            assert rep_cc.json()["items"][0]["dimension_key"] == str(cc.id)

            exp = await client.post(
                "/v2/billing/report/export",
                json={
                    "dimension": "cost_center",
                    "format": "csv",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-31",
                },
            )
            assert exp.status_code == 200
            assert "cost_center" in exp.text
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_g7_branding_accent_domain_and_ha_replica_status():
    cfg = BrandingConfig(color_accent="#00A6FB", custom_domain="ai.example.com")
    assert cfg.color_accent == "#00A6FB"
    assert cfg.custom_domain == "ai.example.com"
    with pytest.raises(ValidationError):
        BrandingConfig(custom_domain="https://ai.example.com/path")

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sc: [
                    HALease.__table__.create(sc),
                    ServerReplica.__table__.create(sc),
                ]
            )
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        async with factory() as session:
            session.add_all(
                [
                    ServerReplica(
                        instance_id="fresh",
                        hostname="h1",
                        role="leader",
                        version="1.0",
                        coordinator="postgres",
                        db_ready=True,
                        started_at=now,
                        last_heartbeat_at=now,
                    ),
                    ServerReplica(
                        instance_id="old",
                        hostname="h2",
                        role="standby",
                        version="1.0",
                        coordinator="postgres",
                        db_ready=True,
                        started_at=now - timedelta(hours=1),
                        last_heartbeat_at=now - timedelta(minutes=10),
                    ),
                ]
            )
            await session.commit()

        app = FastAPI()
        app.state.coordinator = None
        app.state.server_config = SimpleNamespace(ha_lease_ttl_seconds=30)
        app.include_router(system_ha_routes.router, prefix="/v2/system/ha")

        async def _override():
            async with factory() as s:
                yield s

        app.dependency_overrides[get_session] = _override
        app.dependency_overrides[
            system_ha_routes.PlatformAdminDep.__metadata__[0].dependency
        ] = lambda: SimpleNamespace(id=1, is_admin=True)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            res = await client.get("/v2/system/ha/status")
        assert res.status_code == 200
        statuses = {r["instance_id"]: r["status"] for r in res.json()["replicas"]}
        assert statuses == {"fresh": "online", "old": "stale"}
    finally:
        await engine.dispose()
