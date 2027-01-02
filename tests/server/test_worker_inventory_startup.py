"""Worker reports need the private inventory table even on ordinary clusters."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.server.server import Server
from tests.worker_inventory_db import create_native_generation


class _ReachedBootstrap(Exception):
    pass


@pytest.mark.asyncio
@pytest.mark.parametrize("layout", ["migrated", "missing", "incomplete"])
async def test_inventory_schema_checked_before_server_bootstrap(layout):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            if layout == "migrated":
                await conn.run_sync(create_native_generation)
            elif layout == "incomplete":
                await conn.exec_driver_sql(
                    "CREATE TABLE worker_native_inventory_generations "
                    "(worker_id INTEGER PRIMARY KEY)"
                )

        statements = []

        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def capture(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement.lower())

        server = object.__new__(Server)
        server._init_platform_principal_id = AsyncMock(side_effect=_ReachedBootstrap)
        async with AsyncSession(engine) as session:
            if layout == "migrated":
                with pytest.raises(_ReachedBootstrap):
                    await server._init_data(session)
                server._init_platform_principal_id.assert_awaited_once_with(session)
            else:
                with pytest.raises(RuntimeError, match="9299d1f807ab"):
                    await server._init_data(session)
                server._init_platform_principal_id.assert_not_awaited()

        assert len(statements) == 1
        assert statements[0].startswith("select ")
        assert "worker_native_inventory_generations" in statements[0]
    finally:
        await engine.dispose()
