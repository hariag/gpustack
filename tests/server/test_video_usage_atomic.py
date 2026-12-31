"""Durability of async video settlements, independent of the gateway buffer."""

import asyncio
from datetime import datetime

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.auth import gateway_metrics_token_auth
from gpustack.routes import gateway_metrics
from gpustack.schemas.api_keys import ApiKey
from gpustack.schemas.clusters import Cluster
from gpustack.schemas.deleted_api_keys import DeletedApiKey
from gpustack.schemas.model_provider import ModelProvider
from gpustack.schemas.model_routes import ModelRoute, ModelRouteTarget
from gpustack.schemas.model_usage import ModelUsage
from gpustack.schemas.model_usage_details import (
    ModelUsageDetails,
    ModelUsageDetailsArchive,
)
from gpustack.schemas.models import Model
from gpustack.schemas.principals import Principal, PrincipalType
from gpustack.schemas.videos import VideoUsageJob
from gpustack.server import metrics_collector as mc, usage_details_archiver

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
            DeletedApiKey,
            ModelRoute,
            ModelRouteTarget,
            Cluster,
            ModelUsage,
            ModelUsageDetails,
            ModelUsageDetailsArchive,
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
        if code != 200:
            assert detail.video_quantity_provenance is None
        else:
            expected = "upstream_reported" if clips == 2 else "request_fallback"
            assert detail.video_quantity_provenance == {
                "count_basis": expected,
                "duration_basis": expected,
                "resolution_basis": "unknown",
                "count_at_limit": False,
                "duration_at_limit": False,
            }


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
            with pytest.raises(mc.VideoUsageUnavailable) as error:
                await _settle(kind)
            assert isinstance(error.value.__cause__, ConnectionError)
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


def _gateway_report(video_id):
    return dict(
        model="demo",
        model_id=1,
        model_route_id=3,
        user_id=98,
        completed=True,
        completed_at=COMPLETED_AT,
        video_job_id=video_id,
        video_job_event="completed",
        media_count=2,
        output_duration_ms=12000,
    )


@pytest_asyncio.fixture
async def gateway_client():
    app = FastAPI()
    app.include_router(gateway_metrics.router)
    app.dependency_overrides[gateway_metrics_token_auth] = lambda: None
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest.mark.asyncio
async def test_gateway_detail_failure_requests_replay_without_double_count(
    engine, gateway_client
):
    await _seed(engine, "pending")
    async with AsyncSession(engine) as session:
        original = (await session.exec(select(VideoUsageJob))).one()
        second = VideoUsageJob(
            **original.model_dump(exclude={"id", "job_key", "request_id"}),
            job_key="3:second",
            request_id="second-request",
        )
        session.add(second)
        await session.commit()

    # The regular report deliberately lacks a request ID: buffer dedup cannot
    # mask double accumulation across a failed attempt and a retry.
    regular = dict(
        model="demo",
        model_id=1,
        user_id=7,
        model_route_id=3,
        completed=True,
        completed_at=COMPLETED_AT,
        input_token=11,
    )
    batch = [regular, _gateway_report("video"), _gateway_report("second")]
    inserts = 0

    def fail_second_detail(conn, cursor, statement, parameters, context, executemany):
        nonlocal inserts
        if (
            context.isinsert
            and context.compiled.statement.table is ModelUsageDetails.__table__
        ):
            inserts += 1
            if inserts == 2:
                raise RuntimeError("private storage diagnostic")

    event.listen(engine.sync_engine, "before_cursor_execute", fail_second_detail)
    try:
        response = await gateway_client.post("/gateway-metrics", json=batch)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", fail_second_detail)
    assert inserts == 2
    assert response.status_code == 503
    assert "private storage diagnostic" not in response.text
    assert not mc.gateway_details_buffer
    await mc.flush_gateway_metrics()
    async with AsyncSession(engine) as session:
        jobs = (await session.exec(select(VideoUsageJob))).all()
        assert {job.job_key: job.status for job in jobs} == {
            JOB_KEY: "metered",
            "3:second": "pending",
        }
        assert (
            await session.exec(select(ModelUsageDetails))
        ).one().request_id == "creator-request"
        assert (await session.exec(select(ModelUsage))).one().request_count == 1

    assert (
        await gateway_client.post("/gateway-metrics", json=batch)
    ).status_code == 200
    await mc.flush_gateway_metrics()
    async with AsyncSession(engine) as session:
        jobs = (await session.exec(select(VideoUsageJob))).all()
        assert len(jobs) == 2 and all(job.status == "metered" for job in jobs)
        details = (await session.exec(select(ModelUsageDetails))).all()
        assert len(details) == 3
        assert {row.request_id for row in details} == {
            "creator-request",
            "second-request",
            None,
        }
        assert all(row.user_id == 7 for row in details)
        usage = (await session.exec(select(ModelUsage))).all()
        assert sum(row.request_count for row in usage) == 3
        assert sum(row.prompt_token_count for row in usage) == 11
        assert sum(row.media_count for row in usage) == 4
        assert sum(row.output_duration_ms for row in usage) == 24000


@pytest.mark.asyncio
async def test_permanent_missing_creator_does_not_trigger_whole_batch_retry(
    engine, gateway_client
):
    await _seed(engine)
    async with AsyncSession(engine) as session:
        job = (await session.exec(select(VideoUsageJob))).one()
        job.user_id = 404
        await session.commit()
    regular = dict(
        model="demo",
        model_id=1,
        user_id=7,
        model_route_id=3,
        completed=True,
        completed_at=COMPLETED_AT,
        request_id="ordinary",
        input_token=9,
    )
    response = await gateway_client.post(
        "/gateway-metrics", json=[_gateway_report("video"), regular]
    )
    assert response.status_code == 200
    await mc.flush_gateway_metrics()
    async with AsyncSession(engine) as session:
        assert (await session.exec(select(VideoUsageJob))).one().status == "delivered"
        assert (
            await session.exec(select(ModelUsageDetails))
        ).one().request_id == "ordinary"
        assert (await session.exec(select(ModelUsage))).one().request_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["created", "delivered", "completed"])
async def test_gateway_retryable_storage_error_does_not_ack_batch(
    engine, gateway_client, monkeypatch, kind
):
    async def unavailable(item):
        raise ConnectionError("temporary database outage")

    monkeypatch.setattr(mc, "process_video_job_event", unavailable)
    response = await gateway_client.post(
        "/gateway-metrics",
        json=[dict(_gateway_report("video"), video_job_event=kind), dict(model="demo")],
    )
    assert response.status_code == 503
    assert not mc.gateway_details_buffer


@pytest.mark.asyncio
async def test_video_provenance_survives_archival_and_ignores_wire_evidence(
    engine, gateway_client, monkeypatch
):
    await _seed(engine, "pending")
    metric = _gateway_report("video")
    # Reporter-provided provenance (public or private key) is never used.
    metric["video_quantity_provenance"] = {"count_basis": "request_fallback"}
    metric["_video_quantity_provenance"] = {"count_basis": "request_fallback"}
    assert (
        await gateway_client.post("/gateway-metrics", json=[metric])
    ).status_code == 200
    await _check(engine, "metered", 200, 2, 12000)

    async with AsyncSession(engine) as session:
        before = (await session.exec(select(ModelUsageDetails))).one()
        expected_id = before.id
        evidence = before.video_quantity_provenance
    monkeypatch.setattr(
        usage_details_archiver, "async_session", lambda: AsyncSession(engine)
    )
    assert (
        await usage_details_archiver.UsageDetailsArchiver()._archive_batch(
            datetime(2027, 1, 1)
        )
        == 1
    )
    async with AsyncSession(engine) as session:
        assert not (await session.exec(select(ModelUsageDetails))).all()
        archived = (await session.exec(select(ModelUsageDetailsArchive))).one()
        assert archived.id == expected_id
        assert archived.video_quantity_provenance == evidence
        assert archived.media_count == 2
        assert archived.output_duration_ms == 12000


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["actual", "fallback", "cancelled", "failed"])
async def test_video_settlement_keeps_creator_key_identity(engine, kind):
    async with AsyncSession(engine) as session:
        for org_id, name in ((8, "creator-org"), (9, "replacement-org")):
            session.add(
                Principal(
                    id=org_id,
                    kind=PrincipalType.ORG,
                    name=name,
                    is_admin=False,
                    created_at=NOW,
                    updated_at=NOW,
                )
            )
        session.add(
            ApiKey(
                id=10,
                name="creator-key",
                user_id=7,
                owner_principal_id=8,
                access_key="synthetic-video-key",
                hashed_secret_key="synthetic-hash",
                is_custom=True,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        await session.commit()
        await mc._record_video_job_created(
            session,
            JOB_KEY,
            mc.ModelUsageMetrics(
                model="demo",
                model_id=1,
                model_route_id=3,
                user_id=7,
                access_key="synthetic-video-key",
                api_key_id=10,
                request_id="creator-request",
                request_path="/v1/videos",
                media_count=4,
                output_duration_ms=40000,
                completed=True,
                video_job_event="created",
            ),
        )
        original = await ApiKey.one_by_id(session, 10)
        await session.delete(original)
        session.add(
            DeletedApiKey(
                id=10,
                name="creator-key",
                user_id=7,
                owner_principal_id=8,
                access_key="synthetic-video-key",
                is_custom=True,
                deleted_at=NOW,
            )
        )
        await session.commit()
        session.add(
            ApiKey(
                id=11,
                name="replacement-key",
                user_id=7,
                owner_principal_id=9,
                access_key="synthetic-video-key",
                hashed_secret_key="new-synthetic-hash",
                is_custom=True,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        await session.commit()
        if kind != "cancelled":
            await mc._mark_video_job_delivered(session, JOB_KEY)
    await _settle(kind)
    await _settle(kind)
    async with AsyncSession(engine) as session:
        for table in (ModelUsage, ModelUsageDetails):
            row = (await session.exec(select(table))).one()
            assert row.api_key_id == 10
            assert row.api_key_name == "creator-key"
            assert row.consumer_principal_id == 8
            assert row.request_count == 1
