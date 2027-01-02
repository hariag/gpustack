"""Retry private inventory DDL independently of Alembic marker commits."""

from importlib import import_module
from io import StringIO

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
        "extra_check",
        "update_cascade",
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
        "extra_check": ("BIGINT NOT NULL", "BIGINT NOT NULL CHECK (sequence < 0)"),
        "update_cascade": ("ON DELETE CASCADE", "ON DELETE CASCADE ON UPDATE CASCADE"),
    }[change]
    conn.exec_driver_sql(ddl.replace(before, after))
    with pytest.raises(RuntimeError, match="Unexpected schema"):
        getattr(revision, operation)()
    assert sa.inspect(conn).has_table(TABLE)


@pytest.mark.parametrize("dialect", ["mysql", "postgresql", "sqlite"])
def test_offline_downgrade_never_emits_an_unguarded_drop(dialect):
    revision = import_module(VERSION)
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name=dialect, opts={"as_sql": True, "output_buffer": output}
    )
    with Operations.context(context):
        revision.upgrade()
        with pytest.raises(RuntimeError, match="Offline downgrade"):
            revision.downgrade()
    assert "CREATE TABLE" in output.getvalue()
    assert "DROP TABLE" not in output.getvalue()


@pytest.mark.parametrize(
    "change, expected",
    [
        ("none", True),
        ("restrict", True),
        ("extra_check", False),
        ("extra_unique", False),
        ("missing_rule", False),
        ("composite", False),
        ("wrong_child", False),
        ("wrong_schema", False),
        ("wrong_parent", False),
        ("wrong_key", False),
        ("no_cascade", False),
        ("update_cascade", False),
    ],
)
def test_mysql_constraint_catalog(migration, change, expected):
    # Exercise the catalog queries without relying on SHOW CREATE parsing.
    revision, conn = migration
    conn.connection.driver_connection.create_function("DATABASE", 0, lambda: "main")
    sql = conn.exec_driver_sql
    sql("ATTACH DATABASE ':memory:' AS information_schema")
    sql(
        "CREATE TABLE information_schema.TABLE_CONSTRAINTS AS "
        f"SELECT 'main' TABLE_SCHEMA, '{TABLE}' TABLE_NAME, 'PRIMARY KEY' CONSTRAINT_TYPE "
        f"UNION ALL SELECT 'main', '{TABLE}', 'FOREIGN KEY'"
    )
    sql(
        "CREATE TABLE information_schema.KEY_COLUMN_USAGE AS "
        f"SELECT 'main' TABLE_SCHEMA, '{TABLE}' TABLE_NAME, 'main' CONSTRAINT_SCHEMA, "
        "'fk' CONSTRAINT_NAME, 'worker_id' COLUMN_NAME, 'main' REFERENCED_TABLE_SCHEMA, "
        "'workers' REFERENCED_TABLE_NAME, 'id' REFERENCED_COLUMN_NAME"
    )
    sql(
        "CREATE TABLE information_schema.REFERENTIAL_CONSTRAINTS AS "
        f"SELECT 'main' CONSTRAINT_SCHEMA, '{TABLE}' TABLE_NAME, 'fk' CONSTRAINT_NAME, "
        "'CASCADE' DELETE_RULE, 'NO ACTION' UPDATE_RULE"
    )
    if change in ("extra_check", "extra_unique"):
        kind = "CHECK" if change == "extra_check" else "UNIQUE"
        sql(
            "INSERT INTO information_schema.TABLE_CONSTRAINTS VALUES ('main', ?, ?)",
            (TABLE, kind),
        )
    elif change == "composite":
        sql(
            "INSERT INTO information_schema.KEY_COLUMN_USAGE "
            "SELECT * FROM information_schema.KEY_COLUMN_USAGE"
        )
    elif change == "missing_rule":
        sql("DELETE FROM information_schema.REFERENTIAL_CONSTRAINTS")
    elif change.startswith("wrong_"):
        field = {
            "wrong_child": "COLUMN_NAME",
            "wrong_schema": "REFERENCED_TABLE_SCHEMA",
            "wrong_parent": "REFERENCED_TABLE_NAME",
            "wrong_key": "REFERENCED_COLUMN_NAME",
        }[change]
        sql(f"UPDATE information_schema.KEY_COLUMN_USAGE SET {field} = 'other'")
    elif change != "none":
        action = {
            "restrict": "UPDATE_RULE = 'RESTRICT'",
            "no_cascade": "DELETE_RULE = 'RESTRICT'",
            "update_cascade": "UPDATE_RULE = 'CASCADE'",
        }[change]
        sql(f"UPDATE information_schema.REFERENTIAL_CONSTRAINTS SET {action}")
    assert revision._mysql_constraints_match(conn) is expected
