"""Native capability is private, fenced, monotone and transaction-bound."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.exceptions import ForbiddenException
from gpustack.client.worker_manager_clients import WorkerStatusClient
from gpustack.routes import workers as workers_route
from gpustack.schemas.deeplink_inventory import CAPABILITY_HEADER, SEQUENCE_HEADER
from gpustack.schemas.workers import Worker, WorkerPublicStatus
from gpustack.server import worker_status_buffer as buffer
from gpustack.server.deeplink_inventory_generation import (
    accept_generation,
    active_generation_ids,
    rotate_generation,
)
from gpustack.server.services import WorkerService
from hack.deeplink.test_bw150_native_inventory import sample, status, user

A = "a" * 64
B = "b" * 64


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.execute(sa.text("CREATE TABLE workers (id INTEGER PRIMARY KEY)"))
        await conn.execute(sa.text("INSERT INTO workers VALUES (73), (74)"))
        await conn.execute(
            sa.text(
                "CREATE TABLE worker_native_inventory_generations ("
                "worker_id INTEGER PRIMARY KEY REFERENCES workers(id) ON DELETE CASCADE, "
                "generation VARCHAR(36) NOT NULL, capability_digest VARCHAR(64) NOT NULL, "
                "sequence BIGINT NOT NULL, process_incarnation VARCHAR(36))"
            )
        )
    yield engine
    await engine.dispose()


@pytest.mark.asyncio
async def test_generation_rotation_replay_and_rollback(db):
    inventory = sample()
    async with AsyncSession(db) as session:
        await rotate_generation(session, 73, A)
        assert 73 in await active_generation_ids(session, [73, 74])
        first = await accept_generation(session, 73, A, 1, inventory)
        assert first.sequence == 1
        assert await accept_generation(session, 73, A, 1, inventory) is None
        assert await accept_generation(session, 73, B, 2, inventory) is None
        assert await accept_generation(session, 74, A, 2, inventory) is None
        assert await accept_generation(session, 73, A, 2, sample()) is None
        assert (await accept_generation(session, 73, A, 2, None)).sequence == 2
        await session.commit()
    async with AsyncSession(db) as session:
        assert (await accept_generation(session, 73, A, 3, inventory)).sequence == 3
        await session.rollback()
    async with AsyncSession(db) as session:
        assert (await accept_generation(session, 73, A, 3, inventory)).sequence == 3
        await rotate_generation(session, 73, B)
        assert await accept_generation(session, 73, A, 99, inventory) is None
        second = await accept_generation(session, 73, B, 1, sample())
        assert second.generation != first.generation
        await session.commit()
    async with AsyncSession(db) as session:
        await rotate_generation(session, 73, None)
        assert not await active_generation_ids(session, [73, 74])
        assert await accept_generation(session, 73, B, 2, None) is None
        await session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cap,seq",
    [
        (None, 1),
        ("", 1),
        (A, None),
        (A, 0),
        (A, -1),
        (A, True),
        (A, 2**63),
        ("g" * 64, 1),
    ],
)
async def test_bad_capability_fails_closed(db, cap, seq):
    async with AsyncSession(db) as session:
        await rotate_generation(session, 73, A)
        assert await accept_generation(session, 73, cap, seq, None) is None


@pytest.mark.asyncio
async def test_native_endpoint_uses_locked_authoritative_worker(db, monkeypatch):
    report = sample().model_copy(
        update={
            "worker_id": 74,
            "worker_uuid": "forged",
            "server_received_at": datetime.now(timezone.utc) - timedelta(days=1),
            "server_generation": uuid4(),
            "server_sequence": 999,
        }
    )
    worker = SimpleNamespace(
        id=73,
        worker_uuid="actual",
        deleted_at=None,
        status=None,
        heartbeat_time=None,
        compute_state=lambda: None,
    )
    async with AsyncSession(db) as session:
        await rotate_generation(session, 73, A)
        await session.commit()
    monkeypatch.setattr(workers_route, "async_session", lambda: AsyncSession(db))
    lock = AsyncMock(return_value=worker)
    monkeypatch.setattr(Worker, "one_by_id", lock)

    async def commit_batch(self, rows):
        assert rows == [worker]
        await self.session.commit()

    monkeypatch.setattr(WorkerService, "batch_update", commit_batch)
    worker.heartbeat_time = datetime.now(timezone.utc) + timedelta(seconds=3)
    heartbeat = worker.heartbeat_time
    out = await workers_route.create_worker_status(
        user(), status(report), native_capability=A, native_sequence=1
    )
    assert worker.heartbeat_time == heartbeat
    assert out.status_code == 204
    assert lock.await_args.kwargs == {"for_update": True, "refresh": True}
    native = worker.status.native_bw150_inventory
    assert native.worker_id == 73 and native.worker_uuid == "actual"
    assert (
        native.server_sequence == 1
        and native.server_generation != report.server_generation
    )
    assert native.server_received_at > report.server_received_at
    public = WorkerPublicStatus.model_validate(worker.status.model_dump()).model_dump()
    assert "native_bw150_inventory" not in public
    for cap, seq in [(A, 1), (B, 2), (None, 2)]:
        with pytest.raises(ForbiddenException):
            await workers_route.create_worker_status(
                user(), status(report), native_capability=cap, native_sequence=seq
            )
    stale = report.model_copy(
        update={"collected_at": datetime.now(timezone.utc) - timedelta(minutes=6)}
    )
    with pytest.raises(ForbiddenException):
        await workers_route.create_worker_status(
            user(), status(stale), native_capability=A, native_sequence=2
        )
    assert (
        await workers_route.create_worker_status(
            user(), status(None), native_capability=A, native_sequence=2
        )
    ).status_code == 204
    assert worker.status.native_bw150_inventory is None


@pytest.mark.asyncio
async def test_legacy_buffer_cannot_overwrite_fenced_worker(db, monkeypatch):
    async with AsyncSession(db) as session:
        await rotate_generation(session, 73, A)
        await session.commit()
    live = SimpleNamespace(id=73, deleted_at=None, status=object())
    original = live.status
    monkeypatch.setattr(Worker, "all_by_ids", AsyncMock(return_value=[live]))
    monkeypatch.setattr(buffer, "async_session", lambda: AsyncSession(db))
    persist = AsyncMock()
    monkeypatch.setattr(WorkerService, "batch_update", persist)
    await workers_route.create_worker_status(user(), status(sample()))
    await buffer.flush_worker_status()
    assert live.status is original
    assert persist.await_args.args[0] == []


def test_client_monotone_headers_and_legacy():
    client = WorkerStatusClient(None)
    assert client._headers() == {"Content-Type": "application/json"}
    native = WorkerStatusClient(None, A)
    assert native._headers()[SEQUENCE_HEADER] == "1"
    h = native._headers()
    assert h[CAPABILITY_HEADER] == A and h[SEQUENCE_HEADER] == "2"


@pytest.mark.asyncio
async def test_http_status_header_and_receipt(db, monkeypatch):
    import httpx
    from fastapi import FastAPI
    from gpustack.api.auth import get_current_user
    from gpustack.api.exceptions import register_handlers

    worker = SimpleNamespace(
        id=73,
        worker_uuid="actual",
        deleted_at=None,
        status=None,
        heartbeat_time=None,
        compute_state=lambda: None,
    )
    async with AsyncSession(db) as session:
        await rotate_generation(session, 73, A)
        await session.commit()
    monkeypatch.setattr(workers_route, "async_session", lambda: AsyncSession(db))
    monkeypatch.setattr(Worker, "one_by_id", AsyncMock(return_value=worker))

    async def commit_batch(self, rows):
        await self.session.commit()

    monkeypatch.setattr(WorkerService, "batch_update", commit_batch)
    app = FastAPI()
    register_handlers(app)
    app.add_api_route(
        "/worker-status", workers_route.create_worker_status, methods=["POST"]
    )
    app.dependency_overrides[get_current_user] = user
    payload = status(sample()).model_dump(mode="json")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = WorkerStatusClient(None, A)._headers()
        response = await client.post("/worker-status", headers=headers, json=payload)
        assert response.status_code == 204, response.text
        assert worker.status.native_bw150_inventory.server_sequence == 1
        repeated = await client.post("/worker-status", headers=headers, json=payload)
        assert repeated.status_code == 403
        assert A not in repeated.text
