"""Unit and route tests for alert channels, SSRF guards, HMAC, and cooldown."""

from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.routes import alerts as alerts_routes
from tokenflash.schemas.alerts import AlertChannel, AlertEvent, AlertRule
from tokenflash.schemas.principals import OrgRole
from tokenflash.server.alert_engine import (
    compute_webhook_signature,
    deliver_to_channel,
    resolve_alert,
    trigger_alert,
)
from tokenflash.server.deps import get_session, get_tenant_context
from tokenflash.utils.url_security import URLSecurityError


async def _make_session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [AlertChannel.__table__, AlertRule.__table__, AlertEvent.__table__]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sc: [t.create(sc, checkfirst=True) for t in tables])
    return engine, sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@pytest.mark.asyncio
async def test_alert_ssrf_block_and_hmac_delivery():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["sig"] = request.headers.get("X-TokenFlash-Signature")
        captured["body"] = request.content
        return httpx.Response(200, json={"ok": True})

    ch = AlertChannel(
        name="ops-webhook",
        channel_type="webhook",
        config={"url": "https://hooks.example.com/alert"},
        encrypted_secrets="enc-token",
    )
    with patch(
        "tokenflash.server.alert_engine.decrypt_channel_secrets",
        return_value={"signing_secret": "s3cr3t"},
    ):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ) as mock_client:
            ok, detail = await deliver_to_channel(
                ch,
                {"title": "Test", "message": "hello", "severity": "warning"},
                http_client=mock_client,
            )
    assert ok is True
    assert detail == "http_200"
    assert captured["sig"] == compute_webhook_signature("s3cr3t", captured["body"])

    # Loopback/private URLs must be blocked when SSRF hook runs.
    bad_ch = AlertChannel(
        name="ssrf-test",
        channel_type="webhook",
        config={"url": "http://127.0.0.1:8080/internal"},
    )
    with pytest.raises(URLSecurityError):
        await deliver_to_channel(
            bad_ch, {"title": "Bad", "message": "bad", "severity": "critical"}
        )


@pytest.mark.asyncio
async def test_alert_cooldown_resolve_and_routes():
    engine, factory = await _make_session_factory()
    try:
        async with factory() as session:
            e1 = await trigger_alert(
                session,
                rule_type="worker_offline",
                dedup_key="worker:7",
                severity="critical",
                title="Worker down",
                message="node-7 offline",
                cooldown_minutes=30,
            )
            e2 = await trigger_alert(
                session,
                rule_type="worker_offline",
                dedup_key="worker:7",
                severity="critical",
                title="Worker down again",
                message="node-7 offline",
                cooldown_minutes=30,
            )
            assert e1 is not None
            assert e2 is None
            resolved = await resolve_alert(session, "worker:7")
            assert resolved == 1
            await session.commit()

        from tokenflash.api import exceptions

        app = FastAPI()
        exceptions.register_handlers(app)
        app.include_router(alerts_routes.router, prefix="/v2/alerts")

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
            bad = await client.post(
                "/v2/alerts/channels",
                json={
                    "name": "bad",
                    "channel_type": "webhook",
                    "config": {"url": "file:///etc/passwd"},
                },
            )
            assert bad.status_code == 400

            with patch(
                "tokenflash.routes.alerts.encrypt_channel_secrets",
                return_value="cipher",
            ):
                ch_resp = await client.post(
                    "/v2/alerts/channels",
                    json={
                        "name": "slack",
                        "channel_type": "slack",
                        "config": {"url": "https://hooks.slack.com/services/T/B/X"},
                        "secrets": {"signing_secret": "abc"},
                    },
                )
            assert ch_resp.status_code == 201
            assert ch_resp.json()["has_secrets"] is True
            assert "secrets" not in ch_resp.json()

            events = await client.get("/v2/alerts/events")
            assert events.status_code == 200
            # An org-scoped admin must not see a platform event.
            assert events.json()["items"] == []
            ctx.current_principal_id = None
            events = await client.get("/v2/alerts/events")
            assert events.status_code == 200
            eid = events.json()["items"][0]["id"]
            ack = await client.post(f"/v2/alerts/events/{eid}/ack")
            assert ack.status_code == 200
            assert ack.json()["status"] == "acknowledged"
    finally:
        await engine.dispose()
