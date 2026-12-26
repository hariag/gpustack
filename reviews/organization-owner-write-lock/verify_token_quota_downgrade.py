import asyncio
import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

BASE = Path("/state/install/gpustack/migrations/versions")


def revision(marker):
    f = next(BASE.glob(f"*{marker}*.py"))
    spec = importlib.util.spec_from_file_location(marker, f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def verify(conn):
    with Operations.context(MigrationContext.configure(conn)):
        policy = revision("ae860f3912f1")
        ledger = revision("b7c42d119a60")
        for migration in (policy, ledger):
            try:
                migration.downgrade()
            except RuntimeError:
                pass
            else:
                raise AssertionError("populated records may never be discarded")
        assert (
            conn.execute(
                text("SELECT COUNT(*) FROM org_token_quota_policy")
            ).scalar_one()
            == 2
        )
        assert (
            conn.execute(
                text("SELECT COUNT(*) FROM org_quota_reservation")
            ).scalar_one()
            == 3
        )
        conn.execute(text("CREATE SCHEMA empty_quota_rollback"))
        conn.execute(text("SET LOCAL search_path TO empty_quota_rollback"))
        policy.upgrade()
        assert conn.execute(
            text("SELECT to_regclass('org_token_quota_policy')")
        ).scalar_one()
        policy.downgrade()
        assert (
            conn.execute(
                text("SELECT to_regclass('org_token_quota_policy')")
            ).scalar_one()
            is None
        )


async def main():
    engine = create_async_engine(
        "postgresql+asyncpg://qa_local@127.0.0.1:55432/pair_cli"
    )
    try:
        async with engine.connect() as conn:
            tx = await conn.begin()
            try:
                await conn.run_sync(verify)
            finally:
                await tx.rollback()
        print(
            "G9_TOKEN_POLICY_ROLLBACK "
            "actual_pg_downgrade_refuses_nonempty_policy_and_history=yes "
            "empty_fresh_policy_reversible=yes"
        )
    finally:
        await engine.dispose()


asyncio.run(main())
