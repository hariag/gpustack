"""Exercise reflected DDL and preserve mount intent across version changes."""

import importlib.util
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

_REV = "2026_12_21_1837-1ec753a9b406_model_volume_mounts_forward.py"
_MOUNTS = [{"name": "scratch", "mount_path": "/data/scratch", "read_only": True}]


@pytest.fixture
def migration():
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location(
        "volume_mounts_forward", root / "tokenflash" / "migrations" / "versions" / _REV
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(params=("sqlite", "postgres"))
def connection(request):
    if request.param == "postgres":
        url = os.getenv("TOKENFLASH_VOLUME_MOUNTS_TEST_DB")
        if not url:
            pytest.skip("set a disposable TOKENFLASH_VOLUME_MOUNTS_TEST_DB URL")
        engine = sa.create_engine(url)
    else:
        engine = sa.create_engine("sqlite://")

    with engine.begin() as conn:
        if request.param == "postgres":
            assert conn.dialect.name == "postgresql"
            assert conn.execute(sa.text("SELECT current_database()")).scalar_one() == (
                "tokenflash_volume_mounts_test"
            )
            schema = "test_mounts_" + uuid4().hex
            conn.execute(sa.text(f"CREATE SCHEMA {schema}"))
            conn.execute(sa.text(f"SET LOCAL search_path TO {schema}"))
        yield conn
        if request.param == "postgres":
            conn.execute(sa.text(f"DROP SCHEMA {schema} CASCADE"))

    engine.dispose()


def _create_models(connection, column_sql=""):
    connection.execute(
        sa.text(f"CREATE TABLE models (id INTEGER NOT NULL PRIMARY KEY{column_sql})")
    )


def _read(connection):
    models = sa.Table("models", sa.MetaData(), autoload_with=connection)
    return connection.execute(
        sa.select(
            models.c.id,
            models.c.volume_mounts,
            models.c.volume_mounts.is_(None),
        ).order_by(models.c.id)
    ).all()


def _write_mount_intent(connection):
    # Preserve three distinct storage intents, not just nonempty mounted rows.
    models = sa.Table("models", sa.MetaData(), autoload_with=connection)
    connection.execute(
        models.insert(),
        [
            {"id": 2, "volume_mounts": []},
            {"id": 3, "volume_mounts": _MOUNTS},
        ],
    )


def test_missing_column_and_existing_rows(connection, migration):
    _create_models(connection)
    connection.execute(sa.text("INSERT INTO models (id) VALUES (1)"))
    with Operations.context(MigrationContext.configure(connection)):
        migration.upgrade()

    columns = {c["name"]: c for c in sa.inspect(connection).get_columns("models")}
    assert columns["volume_mounts"]["nullable"] is True
    assert columns["volume_mounts"]["default"] is None
    assert isinstance(columns["volume_mounts"]["type"], sa.JSON)
    assert _read(connection) == [(1, None, True)]
    _write_mount_intent(connection)

    with Operations.context(MigrationContext.configure(connection)):
        migration.downgrade()
        migration.upgrade()
    assert _read(connection) == [(1, None, True), (2, [], False), (3, _MOUNTS, False)]


def test_preexisting_populated_column_goes_untouched(connection, migration):
    datatype = "JSONB" if connection.dialect.name == "postgresql" else "JSON"
    _create_models(connection, f", volume_mounts {datatype}")
    connection.execute(sa.text("INSERT INTO models (id) VALUES (1)"))
    _write_mount_intent(connection)
    with Operations.context(MigrationContext.configure(connection)):
        migration.upgrade()

    assert _read(connection) == [(1, None, True), (2, [], False), (3, _MOUNTS, False)]


@pytest.mark.parametrize(
    "column",
    ("TEXT", "JSON NOT NULL", "JSON DEFAULT '[]'"),
)
def test_refuses_incompatible_preexisting_column(connection, migration, column):
    _create_models(connection, f", volume_mounts {column}")
    connection.execute(
        sa.text("INSERT INTO models (id, volume_mounts) VALUES (1, '[]')")
    )
    with (
        Operations.context(MigrationContext.configure(connection)),
        pytest.raises(RuntimeError, match="must be nullable JSON with no default"),
    ):
        migration.upgrade()
    existing = connection.execute(
        sa.text("SELECT volume_mounts FROM models WHERE id=1")
    ).scalar_one()
    assert (json.loads(existing) if isinstance(existing, str) else existing) == []


def test_refuses_missing_models_table(connection, migration):
    with (
        Operations.context(MigrationContext.configure(connection)),
        pytest.raises(RuntimeError, match="required models table"),
    ):
        migration.upgrade()


@pytest.fixture
def scheduler_migration():
    root = Path(__file__).resolve().parents[2]
    filename = "2026_12_21_1838-506b048e3491_scheduler_validation_forward.py"
    spec = importlib.util.spec_from_file_location(
        "scheduler_validation_forward",
        root / "tokenflash" / "migrations" / "versions" / filename,
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _scheduler_tables(connection, model_col="", instance_col=""):
    _create_models(connection, model_col)
    connection.execute(
        sa.text(
            "CREATE TABLE model_instances "
            f"(id INTEGER NOT NULL PRIMARY KEY{instance_col})"
        )
    )
    for table in ("models", "model_instances"):
        connection.execute(sa.text(f"INSERT INTO {table} (id) VALUES (1)"))


def _scheduler_state(connection):
    models = sa.Table("models", sa.MetaData(), autoload_with=connection)
    instances = sa.Table("model_instances", sa.MetaData(), autoload_with=connection)
    return (
        connection.execute(sa.select(models.c.scheduler_validation)).scalar_one(),
        connection.execute(
            sa.select(instances.c.scheduler_validation_result)
        ).scalar_one(),
    )


@pytest.mark.parametrize("preexisting", (False, True))
def test_scheduler_fields_compatible_or_missing(
    connection, scheduler_migration, preexisting
):
    mode = "warn"
    result = {"status": "warning", "message": "fixture"}
    if preexisting:
        _scheduler_tables(
            connection,
            ", scheduler_validation VARCHAR(6)",
            ", scheduler_validation_result JSON",
        )
        connection.execute(
            sa.text("UPDATE models SET scheduler_validation = :mode"), {"mode": mode}
        )
        cast = (
            "CAST(:result AS JSON)"
            if connection.dialect.name == "postgresql"
            else ":result"
        )
        connection.execute(
            sa.text(f"UPDATE model_instances SET scheduler_validation_result = {cast}"),
            {"result": json.dumps(result)},
        )
    else:
        _scheduler_tables(connection)

    with Operations.context(MigrationContext.configure(connection)):
        scheduler_migration.upgrade()
        scheduler_migration.downgrade()
        scheduler_migration.upgrade()

    expected = (mode, result) if preexisting else (None, None)
    assert _scheduler_state(connection) == expected


def test_scheduler_invalid_secondary_field_leaves_primary_unchanged(
    connection, scheduler_migration
):
    _scheduler_tables(connection, instance_col=", scheduler_validation_result TEXT")
    with (
        Operations.context(MigrationContext.configure(connection)),
        pytest.raises(
            RuntimeError, match="model_instances.scheduler_validation_result"
        ),
    ):
        scheduler_migration.upgrade()

    assert {c["name"] for c in sa.inspect(connection).get_columns("models")} == {"id"}
