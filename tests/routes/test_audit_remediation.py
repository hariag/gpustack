"""Regression tests verifying all P0/P1 backend audit remediations."""

from datetime import date, datetime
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
from tokenflash.api.management_audit import ManagementAuditMiddleware
from tokenflash.routes import billing as billing_routes
from tokenflash.routes import ip_access_rules as ip_routes
from tokenflash.routes import system_ha as system_ha_routes
from tokenflash.schemas.alerts import AlertEvent, AlertRule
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
from tokenflash.schemas.ip_access_rules import IPAccessRule
from tokenflash.schemas.metered_usage import METER_INSTANCE_UPTIME, MeteredUsage
from tokenflash.schemas.model_usage import ModelUsage, OperationEnum
from tokenflash.schemas.model_usage_details import ModelUsageDetails
from tokenflash.schemas.models import Model, ModelInstance, ModelInstanceStateEnum
from tokenflash.schemas.principals import OrgRole
from tokenflash.schemas.quotas import (
    QuotaActionEnum,
    QuotaPeriodEnum,
    QuotaPolicy,
    QuotaPolicyCreate,
    QuotaResourceEnum,
    QuotaScopeEnum,
    QuotaUsageCounter,
)
from tokenflash.schemas.rate_limits import RateLimitPolicy
from tokenflash.security_ip import build_snapshot, invalidate_ip_rules_cache
from tokenflash.server.alert_engine import (
    _validate_smtp_host_ssrf,
    evaluate_gpu_unhealthy_alerts,
    evaluate_instance_crash_loop_alerts,
)
from tokenflash.server.app import _IPAccessControlMiddleware
from tokenflash.server.billing_engine import (
    auto_generate_previous_month_invoices,
    rate_metered_usage_rows,
    rate_model_usage_rows,
)
from tokenflash.server.deps import get_session, get_tenant_context
from tokenflash.server.ldap_auth import sync_ldap_users_once
from tokenflash.server.metrics_collector import _record_flushed_details_for_quotas
from tokenflash.server.quota_service import (
    check_token_quota_sync,
    count_active_org_model_gpus,
    invalidate_quota_cache,
    refresh_quota_cache,
)
from tokenflash.server.rate_limit_service import (
    acquire_concurrency_limit,
    invalidate_rate_limit_cache,
    refresh_rate_limit_cache,
    release_concurrency_limit,
    reset_local_rate_limiter,
)
from tokenflash.server.settings.ip_access import IPAccessControlConfig
from tokenflash.topology.resource_graph import build_resource_topology_graph
from tokenflash.utils.url_security import URLSecurityError


@pytest.mark.asyncio
async def test_quota_flush_hook_uses_resolved_detail_dict_fields():
    invalidate_quota_cache()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        QuotaPolicy.__table__,
        QuotaUsageCounter.__table__,
        AlertRule.__table__,
        AlertEvent.__table__,
    ]
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sc: [t.create(sc, checkfirst=True) for t in tables]
            )
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            session.add(
                QuotaPolicy(
                    owner_principal_id=7,
                    scope_type=QuotaScopeEnum.ORGANIZATION.value,
                    scope_id=7,
                    resource_type=QuotaResourceEnum.TOKENS.value,
                    period=QuotaPeriodEnum.DAILY.value,
                    limit_value=100,
                    action=QuotaActionEnum.BLOCK.value,
                )
            )
            await session.commit()
            await refresh_quota_cache(session)

        class _Ctx:
            async def __aenter__(self):
                self.s = factory()
                return self.s

            async def __aexit__(self, *args):
                await self.s.close()

        with patch(
            "tokenflash.server.metrics_collector.async_session",
            return_value=_Ctx(),
        ):
            await _record_flushed_details_for_quotas(
                [
                    {
                        "prompt_token_count": 70,
                        "completion_token_count": 40,
                        "consumer_principal_id": 7,
                        "owner_principal_id": 7,
                        "user_id": 1,
                        "api_key_id": 2,
                        "model_route_id": None,
                    }
                ]
            )
        decision = check_token_quota_sync(org_id=7, estimated_tokens=1)
        assert decision.allowed is False
    finally:
        invalidate_quota_cache()
        await engine.dispose()


def test_quota_threshold_validator_rejects_inverted_thresholds():
    with pytest.raises(ValidationError):
        QuotaPolicyCreate(
            scope_type=QuotaScopeEnum.ORGANIZATION,
            scope_id=1,
            resource_type=QuotaResourceEnum.TOKENS,
            period=QuotaPeriodEnum.DAILY,
            limit_value=100,
            warn_threshold_pct=95,
            critical_threshold_pct=80,
        )


@pytest.mark.asyncio
async def test_count_active_org_model_gpus_counts_instances_and_replicas():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sc: [
                    Model.__table__.create(sc, checkfirst=True),
                    ModelInstance.__table__.create(sc, checkfirst=True),
                ]
            )
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            m1 = Model(
                name="m1",
                owner_principal_id=10,
                replicas=1,
                source="huggingface",
                huggingface_repo_id="org/m1",
            )
            m2 = Model(
                name="m2",
                owner_principal_id=10,
                replicas=2,
                source="huggingface",
                huggingface_repo_id="org/m2",
            )
            session.add_all([m1, m2])
            await session.commit()
            await session.refresh(m1)
            session.add(
                ModelInstance(
                    name="mi1",
                    model_id=m1.id,
                    model_name="m1",
                    owner_principal_id=10,
                    gpu_indexes=[0, 1],
                    state=ModelInstanceStateEnum.RUNNING,
                    source="huggingface",
                    huggingface_repo_id="org/m1",
                )
            )
            await session.commit()
            # m1 uses 2 GPUs from instance; m2 has no instance yet so counts replicas=2.
            assert await count_active_org_model_gpus(session, 10) == 4
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_rate_limit_concurrency_acquire_and_release():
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
                    owner_principal_id=5,
                    scope_type="api_key",
                    scope_id=9,
                    max_concurrent_requests=1,
                )
            )
            await session.commit()
            await refresh_rate_limit_cache(session)
        d1, keys1 = acquire_concurrency_limit(api_key_id=9)
        assert d1.allowed is True and len(keys1) == 1
        d2, keys2 = acquire_concurrency_limit(api_key_id=9)
        assert d2.allowed is False and keys2 == []
        release_concurrency_limit(keys1)
        d3, keys3 = acquire_concurrency_limit(api_key_id=9)
        assert d3.allowed is True and len(keys3) == 1
    finally:
        reset_local_rate_limiter()
        invalidate_rate_limit_cache()
        await engine.dispose()


@pytest.mark.asyncio
async def test_audit_middleware_captures_ip_denied_and_delete_lockout():
    invalidate_ip_rules_cache()
    captured = []
    deny_snap = build_snapshot(
        IPAccessControlConfig(enabled=True, default_action="deny"),
        [],
    )
    from tokenflash.schemas.config import GatewayModeEnum

    app = FastAPI()
    app.state.server_config = SimpleNamespace(
        gateway_mode=GatewayModeEnum.disabled, trusted_proxy_cidrs=[]
    )
    exceptions.register_handlers(app)
    app.add_middleware(_IPAccessControlMiddleware, cfg=SimpleNamespace())
    app.add_middleware(ManagementAuditMiddleware)

    @app.get("/v2/ping")
    async def _ping():
        return {"ok": True}

    with (
        patch(
            "tokenflash.security_ip.get_cached_ip_snapshot_sync",
            return_value=deny_snap,
        ),
        patch(
            "tokenflash.api.management_audit._schedule_persist",
            side_effect=lambda rec: captured.append(rec),
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/v2/ping")
    assert resp.status_code == 403
    assert len(captured) == 1
    assert captured[0]["action"] == "ip.denied"
    assert captured[0]["status_code"] == 403

    # Test DELETE lockout protection on platform IP rule.
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda sc: IPAccessRule.__table__.create(sc))
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            rule = IPAccessRule(
                scope_type="platform",
                rule_type="allow",
                cidr="127.0.0.1/32",
                enabled=True,
            )
            session.add(rule)
            await session.commit()
            await session.refresh(rule)
            rid = rule.id

        app2 = FastAPI()
        exceptions.register_handlers(app2)
        app2.state.server_config = SimpleNamespace(
            gateway_mode=GatewayModeEnum.disabled, trusted_proxy_cidrs=[]
        )
        app2.include_router(ip_routes.router, prefix="/v2/ip-access-rules")

        async def _override():
            async with factory() as s:
                yield s

        ctx = SimpleNamespace(
            is_platform_admin=True,
            org_role=OrgRole.OWNER,
            current_principal_id=1,
            user=SimpleNamespace(id=1, is_admin=True),
        )
        app2.dependency_overrides[get_session] = _override
        app2.dependency_overrides[get_tenant_context] = lambda: ctx
        with patch(
            "tokenflash.routes.ip_access_rules.load_ip_rules_snapshot",
            new=AsyncMock(return_value=deny_snap),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app2), base_url="http://test"
            ) as client:
                del_resp = await client.delete(f"/v2/ip-access-rules/{rid}")
        assert del_resp.status_code == 422
    finally:
        invalidate_ip_rules_cache()
        await engine.dispose()


@pytest.mark.asyncio
async def test_billing_incremental_auto_invoice_and_cost_center_409():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        CostCenter.__table__,
        CostCenterAssignment.__table__,
        PricingRate.__table__,
        BillingExchangeRate.__table__,
        BillingLineItem.__table__,
        BillingInvoice.__table__,
        MeteredUsage.__table__,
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
            session.add_all(
                [
                    PricingRate(
                        meter_type=MeterTypeEnum.GPU_INSTANCE_SKU.value,
                        target_key="*",
                        unit_scale=Decimal("3600"),
                        unit_price=Decimal("2.00"),
                        effective_from=datetime(2026, 1, 1),
                    ),
                    MeteredUsage(
                        consumer_principal_id=3,
                        owner_principal_id=3,
                        meter_key=METER_INSTANCE_UPTIME,
                        resource_type="gpu_instance",
                        resource_id=1,
                        resource_name="old",
                        sku="s1",
                        sku_count=Decimal("1"),
                        bucket_start=datetime(2026, 10, 1, 10, 0),
                        quantity=3600,
                        unit="seconds",
                        sealed_at=datetime(2026, 10, 1, 12, 0),
                    ),
                    MeteredUsage(
                        consumer_principal_id=3,
                        owner_principal_id=3,
                        meter_key=METER_INSTANCE_UPTIME,
                        resource_type="gpu_instance",
                        resource_id=2,
                        resource_name="recent",
                        sku="s1",
                        sku_count=Decimal("1"),
                        bucket_start=datetime(2026, 12, 20, 10, 0),
                        quantity=3600,
                        unit="seconds",
                        sealed_at=datetime(2026, 12, 20, 12, 0),
                    ),
                    ModelUsage(
                        consumer_principal_id=3,
                        owner_principal_id=3,
                        model_name="m",
                        date=date(2026, 12, 20),
                        prompt_token_count=10,
                        completion_token_count=5,
                        request_count=1,
                        operation=OperationEnum.CHAT_COMPLETION,
                    ),
                ]
            )
            await session.commit()
            assert (
                await rate_metered_usage_rows(
                    session, since=datetime(2026, 12, 15, 0, 0)
                )
                == 1
            )
            assert (
                await rate_model_usage_rows(session, since_date=date(2026, 12, 25)) == 0
            )
            await session.commit()
            # Previous month from 2027-01-01 is 2026-12.
            assert (
                await auto_generate_previous_month_invoices(
                    session, now=datetime(2027, 1, 1, 0, 5)
                )
                == 1
            )
            await session.commit()
            # Idempotent second run creates 0.
            assert (
                await auto_generate_previous_month_invoices(
                    session, now=datetime(2027, 1, 1, 1, 0)
                )
                == 0
            )

        app = FastAPI()
        exceptions.register_handlers(app)
        app.include_router(billing_routes.router, prefix="/v2/billing")

        async def _override():
            async with factory() as s:
                yield s

        ctx = SimpleNamespace(
            is_platform_admin=True,
            org_role=OrgRole.OWNER,
            current_principal_id=3,
            user=SimpleNamespace(id=1, is_admin=True),
        )
        app.dependency_overrides[get_session] = _override
        app.dependency_overrides[get_tenant_context] = lambda: ctx
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            r1 = await client.post(
                "/v2/billing/cost-centers",
                json={"owner_principal_id": 3, "code": "ENG", "name": "Eng"},
            )
            assert r1.status_code == 201
            r2 = await client.post(
                "/v2/billing/cost-centers",
                json={"owner_principal_id": 3, "code": "ENG", "name": "Eng Dup"},
            )
            assert r2.status_code == 409
    finally:
        await engine.dispose()


def test_topology_cluster_filter_excludes_orphan_models():
    graph = build_resource_topology_graph(
        clusters=[
            SimpleNamespace(id=1, name="c1", owner_principal_id=1),
            SimpleNamespace(id=2, name="c2", owner_principal_id=1),
        ],
        workers=[],
        model_instances=[],
        models=[
            SimpleNamespace(
                id=10, name="m-c1", cluster_id=1, replicas=1, ready_replicas=1
            ),
            SimpleNamespace(
                id=20, name="m-c2", cluster_id=2, replicas=1, ready_replicas=1
            ),
        ],
        cluster_id=1,
    )
    node_ids = {n.id for n in graph.nodes}
    assert "model:10" in node_ids
    assert "model:20" not in node_ids


def test_smtp_ssrf_blocks_loopback():
    with pytest.raises(URLSecurityError):
        _validate_smtp_host_ssrf("127.0.0.1", 25)


@pytest.mark.asyncio
async def test_alert_evaluators_gpu_and_crash_loop():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [AlertRule.__table__, AlertEvent.__table__]
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sc: [t.create(sc, checkfirst=True) for t in tables]
            )
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            session.add_all(
                [
                    AlertRule(
                        name="gpu",
                        rule_type="gpu_unhealthy",
                        severity="critical",
                        channel_ids=[],
                    ),
                    AlertRule(
                        name="crash",
                        rule_type="instance_crash_loop",
                        severity="warning",
                        channel_ids=[],
                    ),
                ]
            )
            await session.commit()

            fake_workers = [
                SimpleNamespace(
                    id=1,
                    name="w1",
                    status=SimpleNamespace(
                        gpu_devices=[
                            SimpleNamespace(index=0, state="unhealthy", temperature=95)
                        ]
                    ),
                )
            ]
            fake_instances = [
                SimpleNamespace(
                    id=2,
                    name="inst-bad",
                    state=ModelInstanceStateEnum.ERROR,
                    restart_count=6,
                )
            ]

            orig_exec = session.exec

            async def _patched_exec(stmt):
                sql = str(stmt)
                if "FROM workers" in sql:
                    return SimpleNamespace(all=lambda: fake_workers)
                if "FROM model_instances" in sql:
                    return SimpleNamespace(all=lambda: fake_instances)
                return await orig_exec(stmt)

            session.exec = _patched_exec
            assert await evaluate_gpu_unhealthy_alerts(session) == 1
            assert await evaluate_instance_crash_loop_alerts(session) == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_ldap_sync_deactivates_missing_or_disabled_user():
    class _FakeConn:
        def __init__(self):
            self.entries = []

        def search(self, search_base, search_filter, attributes):
            if "alice" in search_filter:
                # Active user with group
                self.entries = [{"dn": "uid=alice,dc=x", "memberOf": ["cn=devs,dc=x"]}]
            elif "bob" in search_filter:
                # AD ACCOUNTDISABLE flag set
                self.entries = [{"dn": "uid=bob,dc=x", "userAccountControl": "514"}]
            else:
                self.entries = []

        def unbind(self):
            pass

    alice = SimpleNamespace(id=1, name="alice", is_active=True)
    bob = SimpleNamespace(id=2, name="bob", is_active=True)
    fake_session = SimpleNamespace(
        exec=AsyncMock(return_value=SimpleNamespace(all=lambda: [alice, bob])),
        add=lambda _obj: None,
        commit=AsyncMock(),
    )
    cfg = SimpleNamespace(
        ldap_user_base_dn="dc=x",
        ldap_group_sync_enabled=True,
    )
    with (
        patch(
            "tokenflash.server.services.delete_accessible_model_cache",
            new=AsyncMock(),
        ),
        patch(
            "tokenflash.server.services.sync_user_group_memberships",
            new=AsyncMock(),
        ) as sync_groups,
    ):
        stats = await sync_ldap_users_once(
            fake_session, cfg, connection_factory=lambda *a: _FakeConn()
        )
    assert stats == {"checked": 2, "deactivated": 1, "synced_groups": 1}
    assert alice.is_active is True
    assert bob.is_active is False
    sync_groups.assert_awaited_once()


@pytest.mark.asyncio
async def test_ha_step_down_schedules_exit_when_enabled():
    class _FakeLeader:
        is_distributed = True
        instance_id = "rep-1"

        def __init__(self):
            self.released = False

        def is_leader(self):
            return not self.released

        async def release_leadership(self):
            self.released = True

    from tokenflash.schemas.config import GatewayModeEnum

    app = FastAPI()
    app.state.server_config = SimpleNamespace(
        gateway_mode=GatewayModeEnum.disabled, trusted_proxy_cidrs=[]
    )
    exceptions.register_handlers(app)
    app.state.coordinator = _FakeLeader()
    app.state.ha_exit_on_step_down = True
    app.include_router(system_ha_routes.router, prefix="/v2/system/ha")
    app.dependency_overrides[
        system_ha_routes.PlatformAdminDep.__metadata__[0].dependency
    ] = lambda: SimpleNamespace(id=1, is_admin=True)
    with patch.object(system_ha_routes, "_schedule_step_down_exit") as sched:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post("/v2/system/ha/step-down")
    assert resp.status_code == 200
    sched.assert_called_once()


@pytest.mark.asyncio
async def test_alert_channel_cross_tenant_idor_and_smtp_validation():
    from tokenflash.routes import alerts as alert_routes
    from tokenflash.schemas.alerts import AlertChannel
    from tokenflash.server.alert_engine import trigger_alert

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [AlertChannel.__table__, AlertRule.__table__, AlertEvent.__table__]
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sc: [t.create(sc, checkfirst=True) for t in tables]
            )
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            ch_b = AlertChannel(
                owner_principal_id=2,
                name="org-b-hook",
                channel_type="webhook",
                config={"url": "https://hooks.example.com/b"},
            )
            session.add(ch_b)
            await session.commit()
            await session.refresh(ch_b)
            ch_b_id = ch_b.id

        app = FastAPI()
        exceptions.register_handlers(app)
        app.include_router(alert_routes.router, prefix="/v2/alerts")

        async def _override():
            async with factory() as s:
                yield s

        org_a_ctx = SimpleNamespace(
            is_platform_admin=False,
            org_role=OrgRole.OWNER,
            current_principal_id=1,
            user=SimpleNamespace(id=11, is_admin=False),
        )
        app.dependency_overrides[get_session] = _override
        app.dependency_overrides[get_tenant_context] = lambda: org_a_ctx
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            # Org A cannot attach Org B's channel to its rule.
            r_idor = await client.post(
                "/v2/alerts/rules",
                json={
                    "name": "evil",
                    "rule_type": "worker_offline",
                    "channel_ids": [ch_b_id],
                },
            )
            assert r_idor.status_code == 403
            # SMTP localhost rejected at creation time.
            r_smtp = await client.post(
                "/v2/alerts/channels",
                json={
                    "name": "local-smtp",
                    "channel_type": "smtp",
                    "config": {
                        "host": "localhost",
                        "from_address": "a@example.com",
                        "to_addresses": ["b@example.com"],
                    },
                },
            )
            assert r_smtp.status_code == 400

        # trigger_alert for Org A must not deliver to Org B's rule/channel.
        async with factory() as session:
            session.add(
                AlertRule(
                    owner_principal_id=2,
                    name="org-b-rule",
                    rule_type="quota_threshold",
                    channel_ids=[ch_b_id],
                )
            )
            await session.commit()
            with patch(
                "tokenflash.server.alert_engine.deliver_to_channel",
                new=AsyncMock(return_value=(True, "http_200")),
            ) as deliver_mock:
                evt = await trigger_alert(
                    session,
                    rule_type="quota_threshold",
                    dedup_key="org-a-q",
                    severity="warning",
                    title="Org A Quota",
                    message="80%",
                    owner_principal_id=1,
                    deliver=True,
                )
            assert evt is not None
            assert evt.delivery_status == "no_channels"
            deliver_mock.assert_not_awaited()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_ip_acl_disable_last_allow_rule_prevents_lockout():
    from tokenflash.schemas.config import GatewayModeEnum

    deny_snap = build_snapshot(
        IPAccessControlConfig(enabled=True, default_action="deny"), []
    )
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda sc: IPAccessRule.__table__.create(sc))
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            rule = IPAccessRule(
                scope_type="platform",
                rule_type="allow",
                cidr="127.0.0.1/32",
                enabled=True,
            )
            session.add(rule)
            await session.commit()
            await session.refresh(rule)
            rid = rule.id

        app = FastAPI()
        exceptions.register_handlers(app)
        app.state.server_config = SimpleNamespace(
            gateway_mode=GatewayModeEnum.disabled, trusted_proxy_cidrs=[]
        )
        app.include_router(ip_routes.router, prefix="/v2/ip-access-rules")

        async def _override():
            async with factory() as s:
                yield s

        ctx = SimpleNamespace(
            is_platform_admin=True,
            org_role=OrgRole.OWNER,
            current_principal_id=1,
            user=SimpleNamespace(id=1, is_admin=True),
        )
        app.dependency_overrides[get_session] = _override
        app.dependency_overrides[get_tenant_context] = lambda: ctx
        with patch(
            "tokenflash.routes.ip_access_rules.load_ip_rules_snapshot",
            new=AsyncMock(return_value=deny_snap),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.put(
                    f"/v2/ip-access-rules/{rid}", json={"enabled": False}
                )
        assert resp.status_code == 422
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_audit_verify_catches_tampered_genesis_prev_hash():
    from tokenflash.api.management_audit import (
        _canonical_entry_payload,
        compute_entry_hash,
        verify_audit_chain,
    )
    from tokenflash.schemas.management_audit import ManagementAuditLog

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda sc: ManagementAuditLog.__table__.create(sc))
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            row = ManagementAuditLog(
                created_at=datetime(2026, 12, 31, 0, 0),
                action="user.create",
                category="iam",
                http_method="POST",
                request_path="/v2/users",
                status_code=201,
                result="success",
                seal_id=1,
                prev_hash="f" * 64,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            row.entry_hash = compute_entry_hash(
                row.prev_hash, _canonical_entry_payload(row)
            )
            session.add(row)
            await session.commit()
            res = await verify_audit_chain(session)
            assert res["valid"] is False
            assert res["first_broken_id"] == row.id
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_publish_serializes_concurrent_calls():
    import asyncio
    from tokenflash.server.coordinator.base import Event, EventType
    from tokenflash.server.coordinator.postgres import PostgresCoordinator

    in_flight = 0
    overlap = False

    class _Conn:
        def is_closed(self):
            return False

        async def execute(self, *args):
            nonlocal in_flight, overlap
            in_flight += 1
            if in_flight > 1:
                overlap = True
            await asyncio.sleep(0.01)
            in_flight -= 1

    coord = PostgresCoordinator(SimpleNamespace(), instance_id="p1")
    coord._listen_conn = _Conn()
    ev = Event(type=EventType.CREATED, data={"id": 1})
    await asyncio.gather(
        coord.publish("c", ev), coord.publish("c", ev), coord.publish("c", ev)
    )
    assert overlap is False


@pytest.mark.asyncio
async def test_billing_validation_multi_currency_and_double_issue_409():
    from tokenflash.routes.billing import GenerateInvoiceRequest
    from tokenflash.schemas.billing import PricingRateCreate

    with pytest.raises(ValidationError):
        PricingRateCreate(
            meter_type=MeterTypeEnum.TOKEN_PROMPT,
            unit_scale=Decimal("1000"),
            unit_price=Decimal("1.0"),
            effective_from=datetime(2026, 6, 1),
            effective_to=datetime(2026, 5, 1),
        )
    with pytest.raises(ValidationError):
        GenerateInvoiceRequest(owner_principal_id=1, billing_period="2026-99")

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [BillingLineItem.__table__, BillingInvoice.__table__]
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sc: [t.create(sc, checkfirst=True) for t in tables]
            )
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            session.add_all(
                [
                    BillingLineItem(
                        source_table="model_usages",
                        source_key="u1",
                        meter_type="token_prompt",
                        billing_date=date(2026, 12, 10),
                        owner_principal_id=5,
                        target_key="m",
                        raw_quantity=Decimal("10"),
                        unit_scale=Decimal("1"),
                        unit_price=Decimal("1"),
                        amount=Decimal("10"),
                        currency="USD",
                    ),
                    BillingLineItem(
                        source_table="model_usages",
                        source_key="u2",
                        meter_type="token_prompt",
                        billing_date=date(2026, 12, 10),
                        owner_principal_id=5,
                        target_key="m",
                        raw_quantity=Decimal("5"),
                        unit_scale=Decimal("1"),
                        unit_price=Decimal("1"),
                        amount=Decimal("5"),
                        currency="EUR",
                    ),
                ]
            )
            inv = BillingInvoice(
                owner_principal_id=5,
                billing_period="2026-12",
                status="issued",
                total_amount=Decimal("10"),
                line_item_count=1,
            )
            session.add(inv)
            await session.commit()
            await session.refresh(inv)
            inv_id = inv.id

        app = FastAPI()
        exceptions.register_handlers(app)
        app.include_router(billing_routes.router, prefix="/v2/billing")

        async def _override():
            async with factory() as s:
                yield s

        admin = SimpleNamespace(id=1, is_admin=True)
        ctx = SimpleNamespace(
            is_platform_admin=True,
            org_role=OrgRole.OWNER,
            current_principal_id=5,
            user=admin,
        )
        app.dependency_overrides[get_session] = _override
        app.dependency_overrides[get_tenant_context] = lambda: ctx
        app.dependency_overrides[
            billing_routes.PlatformAdminDep.__metadata__[0].dependency
        ] = lambda: admin
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            summ = await client.get(
                "/v2/billing/summary?start_date=2026-12-01&end_date=2026-12-31&currency=USD"
            )
            assert summ.status_code == 200
            assert Decimal(summ.json()["total_amount"]) == Decimal("10")
            assert Decimal(summ.json()["by_meter_type"]["token_prompt"]) == Decimal(
                "10"
            )
            assert "EUR" not in summ.json()["by_currency"]

            summ_all = await client.get(
                "/v2/billing/summary?start_date=2026-12-01&end_date=2026-12-31"
            )
            assert Decimal(summ_all.json()["by_currency"]["EUR"]) == Decimal("5")
            assert Decimal(summ_all.json()["by_currency"]["USD"]) == Decimal("10")
            # Primary currency (EUR alphabetically) keeps by_meter_type isolated.
            assert Decimal(summ_all.json()["by_meter_type"]["token_prompt"]) == Decimal(
                "5"
            )

            reissue = await client.post(f"/v2/billing/invoices/{inv_id}/issue")
            assert reissue.status_code == 409
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_quota_partial_update_threshold_and_reenable_hierarchy():
    from tokenflash.routes import quotas as quota_routes

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda sc: QuotaPolicy.__table__.create(sc))
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            parent = QuotaPolicy(
                owner_principal_id=1,
                scope_type="organization",
                scope_id=1,
                resource_type="gpu_count",
                period="concurrent",
                limit_value=5,
                enabled=True,
            )
            child = QuotaPolicy(
                owner_principal_id=1,
                scope_type="user",
                scope_id=9,
                resource_type="gpu_count",
                period="concurrent",
                limit_value=10,
                enabled=False,
                warn_threshold_pct=80,
                critical_threshold_pct=95,
            )
            session.add_all([parent, child])
            await session.commit()
            await session.refresh(child)
            cid = child.id

        app = FastAPI()
        exceptions.register_handlers(app)
        app.include_router(quota_routes.router, prefix="/v2/quotas")

        async def _override():
            async with factory() as s:
                yield s

        ctx = SimpleNamespace(
            is_platform_admin=True,
            org_role=OrgRole.OWNER,
            current_principal_id=1,
            user=SimpleNamespace(id=1, is_admin=True),
        )
        app.dependency_overrides[get_session] = _override
        app.dependency_overrides[get_tenant_context] = lambda: ctx
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            bad_thr = await client.put(
                f"/v2/quotas/{cid}", json={"warn_threshold_pct": 99}
            )
            assert bad_thr.status_code == 422

            bad_enable = await client.put(f"/v2/quotas/{cid}", json={"enabled": True})
            assert bad_enable.status_code == 409
    finally:
        await engine.dispose()


def test_branding_svg_sanitizer_strips_animate_and_data_svg_uri():
    from tokenflash.schemas.branding import sanitize_svg

    dirty = (
        b'<svg xmlns="http://www.w3.org/2000/svg">'
        b'<animate attributeName="href" values="javascript:alert(1)"/>'
        b'<image href="data:image/svg+xml;base64,PHN2Zz4="/>'
        b"</svg>"
    )
    cleaned = sanitize_svg(dirty).decode("utf-8").lower()
    assert "<animate" not in cleaned
    assert "data:image/svg+xml" not in cleaned
