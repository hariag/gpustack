"""Retry private inventory DDL independently of Alembic marker commits."""

from importlib import import_module

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
import sqlalchemy as sa


TABLE = "worker_native_inventory_generations"
VERSION = (
    "gpustack.migrations.versions."
    "2026_12_22_0920-9299d1f807ab_native_inventory_generation"
)


@pytest.fixture
def migration():
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE workers (id INTEGER PRIMARY KEY)")
            conn.exec_driver_sql("INSERT INTO workers VALUES (1)")
            with Operations.context(MigrationContext.configure(conn)):
                yield import_module(VERSION), conn
    finally:
        engine.dispose()


def test_retry_after_create_and_drop_before_marker(migration):
    revision, conn = migration
    revision.upgrade()
    events = []

    @sa.event.listens_for(conn, "before_cursor_execute")
    def capture(connection, cursor, statement, parameters, context, executemany):
        if statement.strip().upper().startswith(("CREATE ", "DROP ")):
            events.append(statement)

    revision.upgrade()
    assert events == []
    revision.downgrade()
    revision.downgrade()
    assert len(events) == 1
    assert not sa.inspect(conn).has_table(TABLE)
    assert conn.exec_driver_sql("SELECT id FROM workers").scalar_one() == 1


@pytest.mark.parametrize("operation", ["upgrade", "downgrade"])
def test_reject_preexisting_rows_without_touching_them(migration, operation):
    revision, conn = migration
    revision.upgrade()
    conn.exec_driver_sql(
        f"INSERT INTO {TABLE} (worker_id, generation, capability_digest, sequence) "
        "VALUES (1, 'fixture', 'unused', 7)"
    )
    with pytest.raises(RuntimeError, match="populated"):
        getattr(revision, operation)()
    assert conn.exec_driver_sql(f"SELECT sequence FROM {TABLE}").scalar_one() == 7


@pytest.mark.parametrize("operation", ["upgrade", "downgrade"])
@pytest.mark.parametrize(
    "change",
    [
        "no_pk",
        "no_cascade",
        "wrong_width",
        "missing_column",
        "nullable_sequence",
        "default_sequence",
        "extra_unique",
    ],
)
def test_refuse_incompatible_table(migration, operation, change):
    revision, conn = migration
    ddl = (
        f"CREATE TABLE {TABLE} ("
        "worker_id INTEGER NOT NULL PRIMARY KEY REFERENCES workers (id) "
        "ON DELETE CASCADE, "
        "generation VARCHAR(36) NOT NULL, capability_digest VARCHAR(64) NOT NULL, "
        "sequence BIGINT NOT NULL, process_incarnation VARCHAR(36))"
    )
    before, after = {
        "no_pk": ("PRIMARY KEY ", ""),
        "no_cascade": (" ON DELETE CASCADE", ""),
        "wrong_width": ("VARCHAR(64)", "VARCHAR(32)"),
        "missing_column": (", process_incarnation VARCHAR(36)", ""),
        "nullable_sequence": ("BIGINT NOT NULL", "BIGINT"),
        "default_sequence": ("BIGINT NOT NULL", "BIGINT NOT NULL DEFAULT 0"),
        "extra_unique": ("VARCHAR(64) NOT NULL", "VARCHAR(64) NOT NULL UNIQUE"),
    }[change]
    conn.exec_driver_sql(ddl.replace(before, after))
    with pytest.raises(RuntimeError, match="Unexpected schema"):
        getattr(revision, operation)()
    assert sa.inspect(conn).has_table(TABLE)
