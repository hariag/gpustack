"""Unit and route tests for hierarchical resource quotas."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.api.exceptions import ConflictException
from tokenflash.routes import quotas as quotas_routes
from tokenflash.schemas.alerts import AlertEvent, AlertRule
from tokenflash.schemas.principals import OrgRole
from tokenflash.schemas.quotas import (
    QuotaActionEnum,
    QuotaPeriodEnum,
    QuotaPolicy,
    QuotaReservation,
    QuotaReservationStatusEnum,
    QuotaResourceEnum,
    QuotaScopeEnum,
    QuotaUsageCounter,
)
from tokenflash.server.deps import get_session, get_tenant_context
from tokenflash.server.quota_service import (
    check_token_quota_sync,
    invalidate_quota_cache,
    reconcile_expired_reservations,
    record_token_usage_for_quotas,
    refresh_quota_cache,
    release_quota,
    reserve_quota,
    settle_quota,
    validate_hierarchy_bounds,
)


async def _make_session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    from tokenflash.schemas.models import Model, ModelInstance

    tables = [
        Model.__table__,
        ModelInstance.__table__,
        QuotaPolicy.__table__,
        QuotaUsageCounter.__table__,
        QuotaReservation.__table__,
        AlertRule.__table__,
        AlertEvent.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sc: [t.create(sc, checkfirst=True) for t in tables])
    return engine, sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@pytest.mark.asyncio
async def test_quota_reserve_settle_release_and_expiry():
    invalidate_quota_cache()
    engine, factory = await _make_session_factory()
    try:
        async with factory() as session:
            policy = QuotaPolicy(
                owner_principal_id=10,
                scope_type=QuotaScopeEnum.ORGANIZATION.value,
                scope_id=10,
                resource_type=QuotaResourceEnum.TOKENS.value,
                period=QuotaPeriodEnum.DAILY.value,
                limit_value=100,
                action=QuotaActionEnum.BLOCK.value,
            )
            session.add(policy)
            await session.commit()
            await session.refresh(policy)

            d1 = await reserve_quota(session, policy, attempt_id="a1", amount=60)
            assert d1.allowed is True
            assert d1.remaining == 40

            # Idempotent replay does not double-charge.
            d1_replay = await reserve_quota(session, policy, attempt_id="a1", amount=60)
            assert d1_replay.allowed is True
            assert d1_replay.reason == "replay"
            assert d1_replay.remaining == 40

            # Over-limit block.
            d2 = await reserve_quota(session, policy, attempt_id="a2", amount=50)
            assert d2.allowed is False
            assert d2.reason == "quota_exceeded"
            assert d2.headers()["X-TokenFlash-Quota-Remaining"] == "40"

            # Settle a1 with actual usage 35.
            res = await settle_quota(session, policy.id, "a1", actual_value=35)
            assert res.status == QuotaReservationStatusEnum.SETTLED.value

            # Reserve and release a3.
            d3 = await reserve_quota(session, policy, attempt_id="a3", amount=20)
            assert d3.allowed is True
            rel = await release_quota(session, policy.id, "a3")
            assert rel.status == QuotaReservationStatusEnum.RELEASED.value

            # Reserve with past expiry and reconcile.
            past = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
                minutes=10
            )
            await reserve_quota(
                session, policy, attempt_id="a4", amount=25, ttl_seconds=1, now=past
            )
            expired = await reconcile_expired_reservations(session)
            assert expired == 1
            await session.commit()

            # Cached hot-path check sees used=35, limit=100.
            await refresh_quota_cache(session)
            ok = check_token_quota_sync(org_id=10, estimated_tokens=50)
            assert ok.allowed is True
            assert ok.remaining == 65
            denied = check_token_quota_sync(org_id=10, estimated_tokens=70)
            assert denied.allowed is False

            # Gateway metrics accumulation updates counter and triggers block.
            await record_token_usage_for_quotas(session, tokens=70, org_id=10)
            await session.commit()
            await refresh_quota_cache(session)
            blocked = check_token_quota_sync(org_id=10, estimated_tokens=1)
            assert blocked.allowed is False
    finally:
        invalidate_quota_cache()
        await engine.dispose()


@pytest.mark.asyncio
async def test_quota_hierarchy_bounds_and_crud_routes():
    invalidate_quota_cache()
    engine, factory = await _make_session_factory()
    try:
        async with factory() as session:
            org_policy = QuotaPolicy(
                owner_principal_id=1,
                scope_type=QuotaScopeEnum.ORGANIZATION.value,
                scope_id=1,
                resource_type=QuotaResourceEnum.GPU_COUNT.value,
                period=QuotaPeriodEnum.CONCURRENT.value,
                limit_value=10,
            )
            session.add(org_policy)
            await session.commit()
            await session.refresh(org_policy)

            with pytest.raises(ConflictException):
                await validate_hierarchy_bounds(
                    session,
                    scope_type=QuotaScopeEnum.USER.value,
                    scope_id=99,
                    owner_principal_id=1,
                    resource_type=QuotaResourceEnum.GPU_COUNT.value,
                    period=QuotaPeriodEnum.CONCURRENT.value,
                    model_route_id=0,
                    limit_value=12,
                )

            child = QuotaPolicy(
                owner_principal_id=1,
                scope_type=QuotaScopeEnum.USER.value,
                scope_id=99,
                resource_type=QuotaResourceEnum.GPU_COUNT.value,
                period=QuotaPeriodEnum.CONCURRENT.value,
                limit_value=6,
            )
            session.add(child)
            await session.commit()

            with pytest.raises(ConflictException):
                await validate_hierarchy_bounds(
                    session,
                    scope_type=QuotaScopeEnum.ORGANIZATION.value,
                    scope_id=1,
                    owner_principal_id=1,
                    resource_type=QuotaResourceEnum.GPU_COUNT.value,
                    period=QuotaPeriodEnum.CONCURRENT.value,
                    model_route_id=0,
                    limit_value=4,
                    exclude_policy_id=org_policy.id,
                )

        app = FastAPI()
        app.include_router(quotas_routes.router, prefix="/v2/quotas")

        async def _override_session():
            async with factory() as s:
                yield s

        admin_ctx = SimpleNamespace(
            is_platform_admin=True,
            org_role=OrgRole.OWNER,
            current_principal_id=1,
            user=SimpleNamespace(id=1, is_admin=True),
        )
        app.dependency_overrides[get_session] = _override_session
        app.dependency_overrides[get_tenant_context] = lambda: admin_ctx

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            admin_ctx.current_principal_id = 2
            resp = await client.post(
                "/v2/quotas",
                json={
                    "scope_type": "organization",
                    "scope_id": 2,
                    "resource_type": "tokens",
                    "period": "daily",
                    "limit_value": 5000,
                },
            )
            assert resp.status_code == 201
            pid = resp.json()["id"]
            assert resp.json()["enforcement_mode"] == "eventual_consistent"

            status_resp = await client.get("/v2/quotas/status")
            assert status_resp.status_code == 200
            token_items = [
                it for it in status_resp.json()["items"] if it["policy_id"] == pid
            ]
            assert token_items[0]["max_overshoot_note"] is not None
            assert token_items[0]["warn_threshold_pct"] == 80
            admin_ctx.current_principal_id = 1
            other = (await client.get("/v2/quotas/status")).json()["items"]
            assert all(it["policy_id"] != pid for it in other)
            admin_ctx.current_principal_id = 2

            reset_resp = await client.post(f"/v2/quotas/{pid}/reset")
            assert reset_resp.status_code == 200

            del_resp = await client.delete(f"/v2/quotas/{pid}")
            assert del_resp.status_code == 204

            # Re-creating the same scope/resource after soft-delete resurrects it cleanly.
            re_resp = await client.post(
                "/v2/quotas",
                json={
                    "scope_type": "organization",
                    "scope_id": 2,
                    "resource_type": "tokens",
                    "period": "daily",
                    "limit_value": 9000,
                },
            )
            assert re_resp.status_code == 201
            assert re_resp.json()["id"] == pid
            assert re_resp.json()["limit_value"] == 9000
    finally:
        invalidate_quota_cache()
        await engine.dispose()
