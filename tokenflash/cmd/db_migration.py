import argparse
import logging
import os
import re
import shutil
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import MetaData, Table, func, select, text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    create_async_engine,
)

from tokenflash.cmd.start import get_tokenflash_env
from tokenflash import envs
from tokenflash.utils.db import disable_mysql_autocommit

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
logger.addHandler(logging.StreamHandler(sys.stdout))

revision = "d19176de3b74"  # 0.7.1

TARGET_TABLES = [
    "system_loads",
    "workers",
    "users",
    "api_keys",
    "model_files",
    "models",
    "model_instances",
    "modelinstancemodelfilelink",
    "model_usages",
]


def setup_migrate_cmd(subparsers: argparse._SubParsersAction):
    parser: argparse.ArgumentParser = subparsers.add_parser("migrate")
    parser.add_argument(
        "--migration-data-dir",
        type=str,
        help="Data directory to include the original sqlite file database.db to migrate.",
        default=get_tokenflash_env("MIGRATION_DATA_DIR"),
        required=True,
    )

    parser.add_argument(
        "--database-url",
        type=str,
        help="Target database URL, e.g. postgresql://user:password@host:port/db_name.",
        default=get_tokenflash_env("DATABASE_URL"),
        required=True,
    )

    parser.set_defaults(func=run)


def run(args: argparse.Namespace):
    import asyncio

    asyncio.run(_run(args))


async def _run(args):
    # Use a fresh directory on the data volume. Never clean up by globbing
    # across files that belong to previous imports or to the operator.
    stage = "copying the SQLite snapshot"
    try:
        source = Path(args.migration_data_dir).absolute()
        with TemporaryDirectory(dir=source, prefix="tokenflash-import-") as tmp:
            sqlite_url = f"sqlite:///{_copy_sqlite_file(source, Path(tmp))}"
            async with AsyncExitStack() as stack:
                stage = "initializing database connections"
                old_engine = await init_db_engine(sqlite_url)
                stack.push_async_callback(old_engine.dispose)
                new_engine = await init_db_engine(args.database_url)
                stack.push_async_callback(new_engine.dispose)
                stage = "upgrading the import schemas"
                await upgrade_schema(sqlite_url, args.database_url, old_engine)
                stage = "copying records to an empty target"
                await migrate_all_data(old_engine, new_engine)
        logger.info("Migration completed successfully.")
    except Exception as e:
        # Database exceptions may include the full DSN or row contents.
        logger.error("Migration failed while %s (%s).", stage, type(e).__name__)
        sys.exit(1)


async def upgrade_schema(sqlite_db_url, postgres_db_url, old_engine):
    logger.info("=" * 30 + " Drop views " + "=" * 30)
    await _drop_view(old_engine)

    logger.info("=" * 30 + " SQLite Upgrade " + "=" * 30)
    _run_schema_upgrade(sqlite_db_url, revision)

    logger.info("=" * 30 + " Postgres Upgrade " + "=" * 30)
    _run_schema_upgrade(postgres_db_url, revision)


def _copy_sqlite_file(source: Path, target: Path) -> Path:
    """Copy a stopped database and any pending WAL, leaving the source intact."""
    snapshot = target / "database.db"
    shutil.copyfile(source / "database.db", snapshot)
    with snapshot.open("rb") as stream:
        if stream.read(16) != b"SQLite format 3\x00":
            raise ValueError("Expected a nonempty SQLite database snapshot.")
    wal = source / "database.db-wal"
    if wal.exists():
        shutil.copyfile(wal, target / wal.name)
    return snapshot


def _run_schema_upgrade(db_url: str, revision: str = "head"):
    logger.info("Upgrading database schema to %s.", revision)

    from alembic import command
    from alembic.config import Config as AlembicConfig
    import importlib.util

    spec = importlib.util.find_spec("tokenflash")
    if spec is None:
        raise ImportError("The 'tokenflash' package is not found.")

    pkg_path = spec.submodule_search_locations[0]
    alembic_cfg = AlembicConfig()
    alembic_cfg.set_main_option("script_location", os.path.join(pkg_path, "migrations"))
    alembic_cfg.set_main_option("called_by_db_migration", "true")

    db_url_escaped = db_url.replace("%", "%%")
    alembic_cfg.set_main_option("sqlalchemy.url", db_url_escaped)

    try:
        command.upgrade(alembic_cfg, revision)
    except Exception as e:
        raise RuntimeError(f"Database upgrade failed: {e}") from e
    logger.info("Database schema upgrade completed.")


async def _drop_view(engine: AsyncEngine):
    logger.info("Dropping views in the old database if any.")
    async with engine.begin() as conn:
        await conn.execute(text("DROP VIEW IF EXISTS gpu_devices_view"))


async def migrate_all_data(old_engine: AsyncEngine, new_engine: AsyncEngine):
    """Commit all imported records together, including the sequence check."""
    old_meta, new_meta = MetaData(), MetaData()
    async with old_engine.connect() as source, new_engine.begin() as target:
        await source.run_sync(old_meta.reflect, only=TARGET_TABLES)
        await target.run_sync(new_meta.reflect, only=TARGET_TABLES)
        for name in TARGET_TABLES:
            table = new_meta.tables[name]
            if (await target.execute(select(1).select_from(table).limit(1))).first():
                raise ValueError(f"Refusing to merge into nonempty table {name}.")
        for name in TARGET_TABLES:
            await _migrate_table(
                old_meta.tables[name], new_meta.tables[name], source, target
            )
        await _sync_table_sequence(new_meta, target)


async def _migrate_table(
    old_table: Table, new_table: Table, source: AsyncConnection, target: AsyncConnection
):
    common_cols = [c for c in old_table.columns.keys() if c in new_table.columns]
    if not common_cols:
        raise ValueError(f"No compatible columns for {old_table.name}.")
    stmt = select(*[old_table.c[col] for col in common_cols])
    count = 0
    async with source.stream(stmt) as rows:
        async for batch in rows.mappings().partitions(500):
            await target.execute(new_table.insert(), [dict(row) for row in batch])
            count += len(batch)
    if await target.scalar(select(func.count()).select_from(new_table)) != count:
        raise RuntimeError(f"Row count mismatch for {old_table.name}.")
    logger.info("Staged %d rows for %s.", count, old_table.name)


async def _sync_table_sequence(new_meta: MetaData, target: AsyncConnection):
    synced = 0
    for table_name in TARGET_TABLES:
        table = new_meta.tables[table_name]
        id_col = table.columns.get("id")
        if id_col is None:
            continue
        max_id = await target.scalar(select(func.max(id_col)))
        if max_id is None:
            continue
        await target.execute(
            text("SELECT setval(:seq_name, :max_id)"),
            {"seq_name": f"{table_name}_id_seq", "max_id": max_id},
        )
        synced += 1
    logger.info("Synced %d sequences.", synced)


async def init_db_engine(db_url: str):
    connect_args = {}
    if db_url.startswith("sqlite://"):
        connect_args = {"check_same_thread": False}
        # use async driver
        db_url = re.sub(r'^sqlite://', 'sqlite+aiosqlite://', db_url)
    elif db_url.startswith("postgresql://"):
        from tokenflash.server.init_db import build_postgres_connect_args

        db_url, connect_args = build_postgres_connect_args(db_url, opengauss=False)

    elif db_url.startswith("mysql://"):
        db_url = re.sub(r'^mysql://', 'mysql+asyncmy://', db_url)
    else:
        raise ValueError("Unsupported database scheme.")

    engine = create_async_engine(
        db_url,
        echo=False,
        hide_parameters=True,
        pool_size=envs.DB_POOL_SIZE,
        max_overflow=envs.DB_MAX_OVERFLOW,
        pool_timeout=envs.DB_POOL_TIMEOUT,
        connect_args=connect_args,
    )
    disable_mysql_autocommit(engine.sync_engine)
    return engine
