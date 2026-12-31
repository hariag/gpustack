"""Opt-in real-engine checks; only a fresh local synthetic CI database."""

import asyncio
import os
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.schemas.api_keys import ApiKey
from gpustack.schemas.deleted_api_keys import DeletedApiKey
from gpustack.server.metrics_collector import (
    ModelUsageMetrics,
    _keys_by_access_key,
    _resolve_reported_api_key,
    _tombstones_by_access_key,
)
from gpustack.server.services import DeletedApiKeyService

PREVIOUS = "a5c9d0e3b7f1"
TARGET = "f4c3b7e20d19"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "env,sync_driver,async_driver",
    [
        ("GPUSTACK_TEST_ATTRIBUTION_PG", "postgresql+psycopg2", "postgresql+asyncpg"),
        ("GPUSTACK_TEST_ATTRIBUTION_MYSQL", "mysql+pymysql", "mysql+asyncmy"),
    ],
)
async def test_forward_attribution_and_parallel_recording(
    env, sync_driver, async_driver
):
    raw = os.environ.get(env)
    if not raw:
        pytest.skip("requires isolated local database service")
    url = make_url(raw)
    assert url.drivername == sync_driver
    assert url.host == "127.0.0.1" and url.database == "synthetic_attribution"
    assert url.port is not None
    # Never reuse or clean a populated database. CI provisions each anew.
    engine = sa.create_engine(url)
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "gpustack/migrations"),
    )
    config.set_main_option("sqlalchemy.url", url.render_as_string(hide_password=False))
    try:
        with engine.begin() as conn:
            assert sa.inspect(conn).get_table_names() == []
            conn.exec_driver_sql(
                "CREATE TABLE video_usage_jobs (id INTEGER PRIMARY KEY)"
            )
            conn.exec_driver_sql("INSERT INTO video_usage_jobs (id) VALUES (1)")
        command.stamp(config, PREVIOUS)
        command.upgrade(config, TARGET)
        with engine.begin() as conn:
            inspector = sa.inspect(conn)
            assert inspector.get_foreign_keys("deleted_api_keys") == []
            assert inspector.get_pk_constraint("deleted_api_keys")[
                "constrained_columns"
            ] == ["id"]
            assert any(
                i["name"] == "ix_deleted_api_keys_access_key" and not i["unique"]
                for i in inspector.get_indexes("deleted_api_keys")
            )
            assert conn.exec_driver_sql(
                "SELECT api_key_id FROM video_usage_jobs WHERE id=1"
            ).one() == (None,)
            conn.exec_driver_sql("UPDATE video_usage_jobs SET api_key_id=10 WHERE id=1")
        command.downgrade(config, PREVIOUS)
        command.upgrade(config, TARGET)
        with engine.connect() as conn:
            assert conn.exec_driver_sql(
                "SELECT api_key_id FROM video_usage_jobs WHERE id=1"
            ).one() == (10,)
    finally:
        engine.dispose()

    db = create_async_engine(url.set(drivername=async_driver))
    try:

        def key(id_):
            return ApiKey(
                id=id_,
                name=f"fixture-{id_}",
                user_id=7,
                owner_principal_id=8,
                access_key=f"synthetic-{id_}",
                hashed_secret_key="not-a-real-secret",
                is_custom=True,
            )

        async def record(id_):
            async with AsyncSession(db) as session:
                assert await DeletedApiKeyService(session).record([key(id_)]) == 1
                await session.commit()

        await asyncio.wait_for(
            asyncio.gather(*(record(id_) for id_ in range(10, 18))), timeout=30
        )
        async with AsyncSession(db) as session:
            await DeletedApiKeyService(session).record([key(30)])
            await session.rollback()
        async with AsyncSession(db) as session:
            rows = (await session.exec(select(DeletedApiKey))).all()
            assert sorted(row.id for row in rows) == list(range(10, 18))
            keys = _keys_by_access_key(
                await _tombstones_by_access_key(session, {"synthetic-10"})
            )
            resolved = _resolve_reported_api_key(
                ModelUsageMetrics(
                    model="fixture", access_key="synthetic-10", api_key_id=10
                ),
                keys,
            )
            assert resolved.id == 10 and resolved.owner_principal_id == 8
    finally:
        await db.dispose()
