"""Unit and route tests for sliding-window rate limits and Higress spec."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.gateway.rate_limit import build_higress_rate_limit_spec
from tokenflash.routes import rate_limits as rate_limit_routes
from tokenflash.schemas.principals import OrgRole
from tokenflash.schemas.rate_limits import RateLimitPolicy
from tokenflash.server.deps import get_session, get_tenant_context
from tokenflash.server.rate_limit_service import (
    check_rate_limit,
    check_rate_limit_sync,
    invalidate_rate_limit_cache,
    refresh_rate_limit_cache,
    reset_local_rate_limiter,
)


async def _make_session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(lambda sc: RateLimitPolicy.__table__.create(sc))
    return engine, sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class _FakeRedis:
    def __init__(self):
        self.counts = {}

    async def eval(self, script, numkeys, key, now, window, limit, cost):
        used = self.counts.get(key, 0)
        if used + int(cost) > int(limit):
            return [0, max(0, int(limit) - used)]
        self.counts[key] = used + int(cost)
        return [1, max(0, int(limit) - self.counts[key])]


@pytest.mark.asyncio
async def test_local_and_redis_sliding_window_rate_limits():
    reset_local_rate_limiter()
    invalidate_rate_limit_cache()
    engine, factory = await _make_session_factory()
    try:
        async with factory() as session:
            policy = RateLimitPolicy(
                owner_principal_id=5,
                scope_type="api_key",
                scope_id=42,
                rpm=2,
                tpm=100,
            )
            session.add(policy)
            await session.commit()
            await refresh_rate_limit_cache(session)

            d1 = check_rate_limit_sync(org_id=5, api_key_id=42)
            d2 = check_rate_limit_sync(org_id=5, api_key_id=42)
            d3 = check_rate_limit_sync(org_id=5, api_key_id=42)
            assert d1.allowed is True
            assert d2.allowed is True
            assert d3.allowed is False
            assert check_rate_limit_sync(org_id=6, api_key_id=42).allowed
            assert not check_rate_limit_sync(api_key_id=42).allowed
            hdrs = d3.headers()
            assert hdrs["X-RateLimit-Limit-Requests"] == "2"
            assert int(hdrs["Retry-After"]) >= 1

            fake_redis = _FakeRedis()
            r1 = await check_rate_limit(
                org_id=5, api_key_id=42, estimated_tokens=60, redis_client=fake_redis
            )
            r2 = await check_rate_limit(
                org_id=5, api_key_id=42, estimated_tokens=60, redis_client=fake_redis
            )
            assert r1.allowed is True and r1.distributed is True
            assert r2.allowed is False and r2.distributed is True

            spec = build_higress_rate_limit_spec(
                [policy],
                redis_config={"service_name": "redis.svc", "ssl": True},
            )
            assert spec["limit_by_header"] == "X-Mse-Consumer"
            assert spec["limit_keys"][0]["limit_by_per_minute"] == 2
            assert spec["redis"]["ssl"] is True
    finally:
        reset_local_rate_limiter()
        invalidate_rate_limit_cache()
        await engine.dispose()


@pytest.mark.asyncio
async def test_rate_limit_crud_routes():
    invalidate_rate_limit_cache()
    engine, factory = await _make_session_factory()
    try:
        app = FastAPI()
        app.include_router(rate_limit_routes.router, prefix="/v2/rate-limits")

        async def _override_session():
            async with factory() as s:
                yield s

        ctx = SimpleNamespace(
            is_platform_admin=True,
            org_role=OrgRole.OWNER,
            current_principal_id=1,
            user=SimpleNamespace(id=1, is_admin=True),
        )
        app.dependency_overrides[get_session] = _override_session
        app.dependency_overrides[get_tenant_context] = lambda: ctx

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/v2/rate-limits",
                json={"scope_type": "organization", "scope_id": 1, "rpm": 60},
            )
            assert resp.status_code == 201
            pid = resp.json()["id"]
            assert resp.json()["rpm"] == 60

            upd = await client.put(f"/v2/rate-limits/{pid}", json={"rpm": 120})
            assert upd.status_code == 200
            assert upd.json()["rpm"] == 120

            lst = await client.get("/v2/rate-limits")
            assert lst.status_code == 200
            assert len(lst.json()["items"]) == 1

            dl = await client.delete(f"/v2/rate-limits/{pid}")
            assert dl.status_code == 204

            # Re-creating the same scope after soft-delete resurrects it cleanly.
            re_resp = await client.post(
                "/v2/rate-limits",
                json={"scope_type": "organization", "scope_id": 1, "rpm": 240},
            )
            assert re_resp.status_code == 201
            assert re_resp.json()["id"] == pid
            assert re_resp.json()["rpm"] == 240
    finally:
        invalidate_rate_limit_cache()
        await engine.dispose()
