"""Unit tests for PostgresCoordinator, RedisCoordinator, and /v2/system/ha API."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from tokenflash.api.auth import get_admin_user, get_current_user
from tokenflash.api.tenant import get_tenant_context
from tokenflash.routes import system_ha
from tokenflash.schemas.ha import HALease, ServerReplica
from tokenflash.schemas.principals import PrincipalType
from tokenflash.server.coordinator.base import Event, EventType
from tokenflash.server.coordinator.postgres import (
    PostgresCoordinator,
    advisory_lock_key,
)
from tokenflash.server.coordinator.redis import RedisCoordinator
from tokenflash.server.deps import get_session


def test_advisory_lock_key_is_deterministic_signed_int64():
    k1 = advisory_lock_key("tokenflash_control_plane_leader")
    k2 = advisory_lock_key("tokenflash_control_plane_leader")
    k3 = advisory_lock_key("other_lease")
    assert k1 == k2 and k1 != k3
    assert -(2**63) <= k1 < 2**63


@pytest.mark.asyncio
async def test_postgres_coordinator_lifecycle_and_notify(monkeypatch):
    listeners = {}
    published = []

    class FakeConn:
        def __init__(self, acquire_ok=True):
            self.closed = False
            self.acquire_ok = acquire_ok

        def is_closed(self):
            return self.closed

        async def add_listener(self, channel, cb):
            listeners[channel] = cb

        async def fetchval(self, sql, *args):
            if "pg_try_advisory_lock" in sql:
                return self.acquire_ok
            if "SELECT 1" in sql:
                return 1
            return True

        async def execute(self, sql, channel, payload):
            published.append((channel, json.loads(payload)))

        async def close(self):
            self.closed = True

    conn = FakeConn(acquire_ok=True)
    cfg = SimpleNamespace(ha_instance_id="srv-1", server_id="srv-1")
    coord = PostgresCoordinator(cfg, connect_fn=AsyncMock(return_value=conn))
    monkeypatch.setattr(coord, "_record_lease", AsyncMock())
    monkeypatch.setattr(coord, "_clear_lease", AsyncMock())

    assert await coord.acquire_leadership(30) is True
    assert coord.is_leader() is True
    assert await coord.renew_leadership(30) is True

    # Remote event delivery and self-event filtering
    received = []
    coord.subscribe("model", lambda ev: received.append(ev))
    coord._listen_conn = conn
    await coord.publish("model", Event(type=EventType.UPDATED, data={"id": 42}))
    assert len(published) == 1
    assert published[0][1]["sender"] == "srv-1"

    # Self-message ignored
    coord._on_notification(conn, 1, "tokenflash_events", json.dumps(published[0][1]))
    assert received == []

    # Peer message delivered
    peer_env = {**published[0][1], "sender": "srv-2"}
    coord._on_notification(conn, 2, "tokenflash_events", json.dumps(peer_env))
    assert len(received) == 1 and received[0].id == 42

    # Closed lock connection fails renewal
    conn.closed = True
    assert await coord.renew_leadership(30) is False
    assert coord.is_leader() is False

    await coord.release_leadership()


@pytest.mark.asyncio
async def test_redis_coordinator_lifecycle(monkeypatch):
    store = {}
    published = []

    class FakeRedis:
        async def set(self, key, value, nx=False, px=None):
            if nx and key in store:
                return False
            store[key] = value
            return True

        async def eval(self, script, numkeys, key, instance_id, *args):
            if store.get(key) != instance_id:
                return 0
            if "del" in script:
                del store[key]
            return 1

        async def publish(self, channel, payload):
            published.append((channel, json.loads(payload)))

    client = FakeRedis()
    cfg = SimpleNamespace(
        redis_url="rediss://user:pass@redis.example:6379/0",
        ha_instance_id="r-1",
        server_id="r-1",
    )
    coord = RedisCoordinator(cfg, redis_client=client)
    monkeypatch.setattr(coord, "_record_lease", AsyncMock())

    assert await coord.acquire_leadership(30) is True
    assert await coord.renew_leadership(30) is True
    # Another node cannot acquire while locked
    other = RedisCoordinator(
        SimpleNamespace(ha_instance_id="r-2", server_id="r-2"), redis_client=client
    )
    assert await other.acquire_leadership(30) is False

    await coord.publish("worker", Event(type=EventType.CREATED, data={"id": 7}))
    assert published[0][0] == "tokenflash:events:worker"
    assert published[0][1]["event"]["id"] == 7

    await coord.release_leadership()
    assert await other.acquire_leadership(30) is True


def test_system_ha_status_and_step_down():
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    lease = HALease(
        name="tokenflash_control_plane_leader",
        leader_id="srv-1",
        hostname="host-1",
        term=2,
        acquired_at=now,
        expires_at=now,
    )
    replica = ServerReplica(
        instance_id="srv-1",
        hostname="host-1",
        role="leader",
        version="2.4.0",
        coordinator="postgres",
        db_ready=True,
        started_at=now,
        last_heartbeat_at=now,
    )

    class FakeSession:
        def __init__(self):
            self.calls = 0

        async def exec(self, stmt):
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(first=lambda: lease)
            return SimpleNamespace(all=lambda: [replica])

    class FakePostgresCoordinator:
        is_distributed = True
        instance_id = "srv-1"

        def __init__(self):
            self.release_leadership = AsyncMock()

        def is_leader(self):
            return True

    FakePostgresCoordinator.__name__ = "PostgresCoordinator"
    coord = FakePostgresCoordinator()
    admin = SimpleNamespace(id=1, is_admin=True, kind=PrincipalType.USER)
    ctx = SimpleNamespace(is_platform_admin=True, user=admin, current_principal_id=None)

    app = FastAPI()
    app.include_router(system_ha.router, prefix="/v2/system/ha")
    app.dependency_overrides[get_current_user] = lambda: admin
    app.dependency_overrides[get_admin_user] = lambda: admin
    app.dependency_overrides[get_tenant_context] = lambda: ctx
    app.dependency_overrides[get_session] = lambda: FakeSession()
    app.state.coordinator = coord
    app.state.ha_exit_on_step_down = False

    with TestClient(app) as client:
        res = client.get("/v2/system/ha/status")
        assert res.status_code == 200
        body = res.json()
        assert body["mode"] == "active-passive"
        assert body["role"] == "leader"
        assert body["leader"]["leader_id"] == "srv-1"
        assert len(body["replicas"]) == 1

        step = client.post("/v2/system/ha/step-down")
        assert step.status_code == 200
        assert step.json()["stepped_down"] is True
        coord.release_leadership.assert_awaited_once()
