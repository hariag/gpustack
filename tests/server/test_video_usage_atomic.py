"""Durability of async video settlements, independent of the gateway buffer."""

import asyncio
from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.schemas.api_keys import ApiKey
from gpustack.schemas.clusters import Cluster
from gpustack.schemas.model_provider import ModelProvider
from gpustack.schemas.model_routes import ModelRoute, ModelRouteTarget
from gpustack.schemas.model_usage import ModelUsage
from gpustack.schemas.model_usage_details import ModelUsageDetails
from gpustack.schemas.models import Model
from gpustack.schemas.principals import Principal, PrincipalType
from gpustack.schemas.videos import VideoUsageJob
from gpustack.server import metrics_collector as mc

NOW = datetime(2026, 12, 1, 12)
JOB_KEY = "3:video"
COMPLETED_AT = 1796127000000


@pytest_asyncio.fixture
async def engine(tmp_path, monkeypatch):
    # Each observation, settlement and replay opens a fresh connection.
    db = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'usage.db'}", poolclass=NullPool
    )
    monkeypatch.setattr(mc.db, "engine", db)
    monkeypatch.setattr(mc, "gateway_details_buffer", [])
    monkeypatch.setattr(mc, "gateway_details_by_id", {})
    async with db.begin() as conn:
        for table in (
            Model,
            ModelProvider,
            Principal,
            ApiKey,
            ModelRoute,
            ModelRouteTarget,
            Cluster,
            ModelUsage,
            ModelUsageDetails,
            VideoUsageJob,
        ):
            await conn.run_sync(table.__table__.create)
    async with AsyncSession(db) as session:
        session.add(
            Principal(
                id=7,
                kind=PrincipalType.USER,
                name="creator",
                source="local",
                is_admin=False,
                is_active=True,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        await session.flush()
        session.add(
            Model(
                id=1,
                owner_principal_id=7,
                name="demo",
                source="huggingface",
                created_at=NOW,
                updated_at=NOW,
            )
        )
        await session.commit()
    try:
        yield db
    finally:
        await db.dispose()


async def _seed(engine, status="delivered"):
    async with AsyncSession(engine) as session:
        session.add(
            VideoUsageJob(
                job_key=JOB_KEY,
                status=status,
                model="demo",
                model_id=1,
                user_id=7,
                model_route_id=3,
                requested_count=4,
                requested_duration_ms=10000,
                request_id="creator-request",
                request_path="/v1/videos",
                created_at=NOW,
                updated_at=NOW,
            )
        )
        await session.commit()


async def _settle(kind):
    if kind == "fallback":
        return await mc.reconcile_video_job_delivered_fallback(
            JOB_KEY, completed_at_ms=COMPLETED_AT
        )
    if kind in ("cancelled", "failed"):
        return await mc.reconcile_video_job_termination(
            JOB_KEY, kind, completed_at_ms=COMPLETED_AT
        )
    report = mc.ModelUsageMetrics(
        model="demo",
        completed=True,
        model_id=1,
        user_id=98,
        model_route_id=3,
        media_count=2,
        output_duration_ms=12000,
        completed_at=COMPLETED_AT,
    )
    if kind == "gateway":
        report.video_job_id = "video"
        report.video_job_event = "completed"
        return await mc.ingest_gateway_metrics([report])
    return await mc.reconcile_video_job_completion(JOB_KEY, report)


async def _check(engine, status, code=None, clips=0, duration=None):
    async with AsyncSession(engine) as session:
        job = (await session.exec(select(VideoUsageJob))).one()
        assert job.status == status
        details = (await session.exec(select(ModelUsageDetails))).all()
        rollups = (await session.exec(select(ModelUsage))).all()
        assert not mc.gateway_details_buffer
        if code is None:
            assert not details and not rollups
            return
        (detail,) = details
        (usage,) = rollups
        assert detail.request_id == "creator-request"
        assert detail.user_id == usage.user_id == 7
        assert detail.status_code == code
        assert detail.media_count == usage.media_count == clips
        assert detail.output_duration_ms == duration
        assert usage.output_duration_ms == (duration or 0)
        assert usage.request_count == 1
        assert usage.unknown_duration_requests == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind,status,code,clips,duration",
    [
        ("actual", "metered", 200, 2, 12000),
        ("gateway", "metered", 200, 2, 12000),
        ("fallback", "metered", 200, 4, 40000),
        ("failed", "failed", 500, 0, None),
        ("cancelled", "cancelled", 499, 0, None),
    ],
)
async def test_lost_commit_ack_and_replay(
    engine, monkeypatch, kind, status, code, clips, duration
):
    await _seed(engine, "pending" if kind == "cancelled" else "delivered")
    commit = AsyncSession.commit

    async def lost_ack(session):
        await commit(session)
        raise ConnectionError("lost commit acknowledgement")

    with monkeypatch.context() as m:
        m.setattr(AsyncSession, "commit", lost_ack)
        if kind == "gateway":
            # Ingest isolates event failures from unrelated reports.
            await _settle(kind)
        else:
            with pytest.raises(ConnectionError, match="lost commit"):
                await _settle(kind)
    await _check(engine, status, code, clips, duration)
    await _settle(kind)
    await _settle("actual")
    await mc.flush_gateway_metrics()
    await _check(engine, status, code, clips, duration)


@pytest.mark.asyncio
async def test_detail_failure_rolls_back_rollup_and_claim(engine):
    await _seed(engine)

    def fail_detail(conn, cursor, statement, parameters, context, executemany):
        if (
            context.isinsert
            and context.compiled.statement.table is ModelUsageDetails.__table__
        ):
            raise RuntimeError("detail failed")

    event.listen(engine.sync_engine, "before_cursor_execute", fail_detail)
    try:
        with pytest.raises(RuntimeError, match="detail failed"):
            await _settle("fallback")
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", fail_detail)
    await _check(engine, "delivered")
    await _settle("actual")
    await _check(engine, "metered", 200, 2, 12000)


@pytest.mark.asyncio
async def test_validation_drop_does_not_consume_video(engine, monkeypatch):
    await _seed(engine)
    with monkeypatch.context() as m:
        m.setattr(mc, "_validate_usage_metric", lambda *args, **kwargs: False)
        with pytest.raises(ValueError, match="video usage"):
            await _settle("actual")
    await _check(engine, "delivered")
    await _settle("actual")
    await _check(engine, "metered", 200, 2, 12000)


@pytest.mark.asyncio
async def test_actual_fallback_race_has_one_durable_winner(engine):
    await _seed(engine)
    results = await asyncio.gather(
        *(_settle(kind) for kind in ("actual", "fallback") * 4)
    )
    (winner,) = [result for result in results if result is not None]
    assert (winner.media_count, winner.output_duration_ms) in {(2, 12000), (4, 40000)}
    await _check(engine, "metered", 200, winner.media_count, winner.output_duration_ms)


@pytest.mark.asyncio
async def test_cancellation_before_commit_keeps_job_retryable(engine, monkeypatch):
    await _seed(engine)

    async def cancel(session):
        raise asyncio.CancelledError()

    with monkeypatch.context() as m:
        m.setattr(AsyncSession, "commit", cancel)
        with pytest.raises(asyncio.CancelledError):
            await _settle("actual")
    await _check(engine, "delivered")
    await _settle("actual")
    await _check(engine, "metered", 200, 2, 12000)


@pytest.mark.asyncio
async def test_single_video_without_optional_ids_skips_unfiltered_lookups(
    engine, monkeypatch
):
    await _seed(engine)

    async def unexpected_lookup(*args, **kwargs):
        pytest.fail("no provider, API key or cluster is referenced")

    for cls in (ModelProvider, ApiKey, Cluster):
        monkeypatch.setattr(cls, "all_by_fields", unexpected_lookup)
    await _settle("actual")
    await _check(engine, "metered", 200, 2, 12000)
