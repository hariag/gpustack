"""Request-priority behavior at the forward revision, on real SQLite DDL."""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

import tokenflash.schemas

# Match by revision id rather than file name so timestamp renames do not break the test.
_PATH = next(
    (Path(__file__).resolve().parents[2] / "tokenflash/migrations/versions").glob(
        "*f7915ed4d2a6*.py"
    )
)
_spec = importlib.util.spec_from_file_location("request_priority_forward", _PATH)
migration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(migration)


@pytest.fixture
def db(tmp_path):
    """Minimal pre-priority tables; use actual Alembic inspector and operations."""
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'tokenflash.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE models (id INTEGER PRIMARY KEY, name TEXT)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE principals (id INTEGER PRIMARY KEY, kind TEXT)"
        )
        connection.exec_driver_sql("CREATE TABLE api_keys (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql("INSERT INTO models (id, name) VALUES (1, 'llama')")
    try:
        with engine.connect() as connection:
            with Operations.context(MigrationContext.configure(connection)):
                yield connection
    finally:
        engine.dispose()


def _mode_column(connection):
    return next(
        column
        for column in sa.inspect(connection).get_columns("models")
        if column["name"] == "request_priority_mode"
    )


def _modes(connection):
    return connection.execute(
        sa.text("SELECT request_priority_mode FROM models")
    ).fetchall()


def test_upgrade_adds_the_mode_not_null_and_defaulting_to_off(db):
    connection = db
    migration.upgrade()
    connection.commit()

    column = _mode_column(connection)
    assert column["nullable"] is False
    assert "OFF" in column["default"]
    # The deployment that predates the column is left alone, as it was before.
    assert _modes(connection) == [("OFF",)]


def test_the_mode_takes_each_of_its_four_values(db):
    connection = db
    migration.upgrade()
    connection.commit()

    for mode in ("AUTO", "INCREASE", "DECREASE", "OFF"):
        connection.execute(
            sa.text("UPDATE models SET request_priority_mode = :mode"), {"mode": mode}
        )
        assert _modes(connection) == [(mode,)]


def test_upgrade_twice_adds_the_mode_once(db):
    connection = db
    migration.upgrade()
    connection.commit()
    migration.upgrade()
    connection.commit()

    names = [column["name"] for column in sa.inspect(connection).get_columns("models")]
    assert names.count("request_priority_mode") == 1


def test_downgrade_requires_a_verified_restore_without_dropping_schema(db):
    migration.upgrade()
    db.commit()
    with pytest.raises(RuntimeError, match="restore a verified snapshot"):
        migration.downgrade()
    assert _modes(db) == [("OFF",)]
    assert "request_priority_classes" in sa.inspect(db).get_table_names()


def _unique_indexes(connection):
    return {
        index["name"]: (index["column_names"], index["unique"])
        for index in sa.inspect(connection).get_indexes("request_priority_classes")
    }


def test_upgrade_creates_the_classes_table_with_a_unique_name_and_value(db):
    connection = db
    migration.upgrade()
    connection.commit()

    assert "request_priority_classes" in sa.inspect(connection).get_table_names()
    columns = {
        column["name"]: column
        for column in sa.inspect(connection).get_columns("request_priority_classes")
    }
    # One spelling of "not built in": the column cannot be NULL.
    assert columns["builtin"]["nullable"] is False
    assert columns["builtin"]["default"] is not None
    # A name and a value each belong to one class: both are looked up.
    indexes = _unique_indexes(connection)
    assert indexes["ix_request_priority_classes_name"] == (["name"], True)
    assert indexes["ix_request_priority_classes_value"] == (["value"], True)


def test_settle_names_the_default_for_classless_upgraded_users(db):
    """A database upgraded from before the feature carries no number to
    convert and its users no class: this revision, run once, settles them on
    the baseline anchor rather than leaving it to a startup heuristic that a
    later clearing would look identical to."""
    connection = db
    connection.exec_driver_sql(
        "INSERT INTO principals (id, kind) VALUES (1, 'USER'), (2, 'USER'), (3, 'ORG')"
    )
    connection.commit()
    migration.upgrade()
    connection.commit()

    baseline_id = connection.execute(
        sa.text("SELECT id FROM request_priority_classes WHERE name = 'baseline'")
    ).scalar()
    assert baseline_id is not None
    settled = connection.execute(
        sa.text(
            "SELECT id, request_priority_class_id FROM principals "
            "WHERE kind = 'USER' ORDER BY id"
        )
    ).fetchall()
    assert settled == [(1, baseline_id), (2, baseline_id)]
    # An org is not a caller in the queue.
    org = connection.execute(
        sa.text("SELECT request_priority_class_id FROM principals WHERE kind = 'ORG'")
    ).scalar()
    assert org is None


def test_settle_uses_a_legacy_normal_row_as_the_anchor(db):
    """A database an earlier build of this release seeded carries the anchor
    under its old name `normal` at value 0, and the unique value index would
    reject a second value-0 baseline. The settle lands on that existing row
    rather than inserting a duplicate, leaving the startup sync to rename it."""
    connection = db
    connection.execute(
        sa.text(
            "CREATE TABLE request_priority_classes (id INTEGER PRIMARY KEY, "
            "name TEXT, value INTEGER, builtin INTEGER, is_default INTEGER, "
            "description TEXT, created_at TEXT, updated_at TEXT, deleted_at TEXT)"
        )
    )
    connection.execute(
        sa.text(
            "INSERT INTO request_priority_classes "
            "(id, name, value, builtin, is_default, created_at, updated_at) "
            "VALUES (1, 'normal', 0, 1, 1, '', '')"
        )
    )
    connection.execute(sa.text("INSERT INTO principals (id, kind) VALUES (1, 'USER')"))
    connection.commit()

    migration.upgrade()
    connection.commit()

    # No duplicate value-0 row was inserted.
    count = connection.execute(
        sa.text("SELECT COUNT(*) FROM request_priority_classes WHERE value = 0")
    ).scalar()
    assert count == 1
    settled = connection.execute(
        sa.text("SELECT request_priority_class_id FROM principals WHERE id = 1")
    ).scalar()
    assert settled == 1


@pytest.mark.parametrize("kind", ["principal_number", "key_number", "grant_table"])
def test_legacy_priority_layout_requires_reconciliation_before_mutation(db, kind):
    if kind == "grant_table":
        db.exec_driver_sql(
            "CREATE TABLE api_key_request_priorities (id INTEGER PRIMARY KEY, value INTEGER)"
        )
        db.exec_driver_sql("INSERT INTO api_key_request_priorities VALUES (1, 40)")
        query = "SELECT value FROM api_key_request_priorities"
    else:
        table = "principals" if kind == "principal_number" else "api_keys"
        db.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN request_priority INTEGER")
        db.exec_driver_sql(f"INSERT INTO {table} (id, request_priority) VALUES (1, 40)")
        query = f"SELECT request_priority FROM {table}"
    db.commit()
    with pytest.raises(RuntimeError, match="require an explicit reconciliation"):
        migration.upgrade()
    assert db.exec_driver_sql(query).scalar_one() == 40
    inspector = sa.inspect(db)
    assert not inspector.has_table("request_priority_classes")
    assert {c["name"] for c in inspector.get_columns("models")} == {"id", "name"}
    for table in ("principals", "api_keys"):
        assert "request_priority_class_id" not in {
            c["name"] for c in inspector.get_columns(table)
        }


def test_repeat_does_not_restore_an_explicitly_cleared_class(db):
    db.exec_driver_sql("INSERT INTO principals (id, kind) VALUES (1, 'USER')")
    migration.upgrade()
    db.commit()
    assert (
        db.exec_driver_sql(
            "SELECT request_priority_class_id FROM principals"
        ).scalar_one()
        is not None
    )
    db.exec_driver_sql("UPDATE principals SET request_priority_class_id = NULL")
    db.commit()
    migration.upgrade()
    db.commit()
    assert (
        db.exec_driver_sql(
            "SELECT request_priority_class_id FROM principals"
        ).scalar_one()
        is None
    )
