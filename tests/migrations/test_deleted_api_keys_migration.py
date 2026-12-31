"""The ``deleted_api_keys`` table, folded into the v2.4.0 bundle.

Upgrade creates the table -- the key's id as primary key, FK-less principal
ids, a NOT NULL ``deleted_at`` -- and the index on ``access_key``; downgrade
drops both. Run on SQLite through the bundle's own steps and through the
real revision chain.
"""

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

REVISION = "b6e37a509d24"
PREVIOUS = "f8c4a291bd65"

EXPECTED_COLUMNS = {
    "id": ("INTEGER", False),
    "access_key": ("VARCHAR", False),
    "name": ("VARCHAR", False),
    "is_custom": ("BOOLEAN", False),
    "user_id": ("INTEGER", False),
    "owner_principal_id": ("INTEGER", True),
    "deleted_at": ("TIMESTAMP", False),
}
EXPECTED_INDEXES = {"ix_deleted_api_keys_access_key": ["access_key"]}


def _migration_config(url=None):
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "gpustack/migrations"),
    )
    if url is not None:
        config.set_main_option("sqlalchemy.url", url)
    return config


def _migration_module():
    return (
        ScriptDirectory.from_config(_migration_config()).get_revision(REVISION).module
    )


def _schema(connection):
    inspector = sa.inspect(connection)
    columns = {
        c["name"]: (c["type"].__class__.__name__, c["nullable"])
        for c in inspector.get_columns("deleted_api_keys")
    }
    indexes = {
        ix["name"]: ix["column_names"]
        for ix in inspector.get_indexes("deleted_api_keys")
    }
    return columns, indexes


def test_bundle_step_creates_the_table_and_index_and_downgrade_drops_them():
    module = _migration_module()
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            with Operations.context(MigrationContext.configure(connection)):
                module._upgrade_deleted_api_keys()
                # Re-running on an existing table must be a no-op.
                module._upgrade_deleted_api_keys()

                assert _schema(connection) == (EXPECTED_COLUMNS, EXPECTED_INDEXES)
                inspector = sa.inspect(connection)
                assert inspector.get_foreign_keys("deleted_api_keys") == []
                assert inspector.get_pk_constraint("deleted_api_keys")[
                    "constrained_columns"
                ] == ["id"]

                module._downgrade_deleted_api_keys()
                # Re-running downgrade after removal must be a no-op.
                module._downgrade_deleted_api_keys()
                assert (
                    "deleted_api_keys" not in sa.inspect(connection).get_table_names()
                )
    finally:
        engine.dispose()


def test_upgrade_from_the_previous_revision_creates_the_table_and_downgrade_drops_it(
    tmp_path,
):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'deleted_api_keys.db'}")
    config = _migration_config(str(engine.url))
    try:
        command.stamp(config, PREVIOUS)
        command.upgrade(config, REVISION)
        with engine.connect() as connection:
            assert _schema(connection) == (EXPECTED_COLUMNS, EXPECTED_INDEXES)

        command.downgrade(config, PREVIOUS)
        with engine.connect() as connection:
            assert "deleted_api_keys" not in sa.inspect(connection).get_table_names()
    finally:
        engine.dispose()


def test_forward_revision_reconciles_a_preexisting_fork_head(tmp_path):
    """Exercise only the tombstone repair against its minimal legacy schema."""
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'already_at_head.db'}")
    config = _migration_config(str(engine.url))
    previous = "a5c9d0e3b7f1"
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE video_usage_jobs (id INTEGER PRIMARY KEY)"
            )
            connection.exec_driver_sql("INSERT INTO video_usage_jobs (id) VALUES (1)")
        command.stamp(config, previous)
        command.upgrade(config, "f4c3b7e20d19")
        with engine.begin() as connection:
            assert _schema(connection) == (EXPECTED_COLUMNS, EXPECTED_INDEXES)
            assert sa.inspect(connection).get_foreign_keys("deleted_api_keys") == []
            assert connection.exec_driver_sql(
                "SELECT api_key_id FROM video_usage_jobs WHERE id=1"
            ).one() == (None,)
            connection.exec_driver_sql(
                "UPDATE video_usage_jobs SET api_key_id=1 WHERE id=1"
            )
            connection.execute(
                sa.text(
                    "INSERT INTO deleted_api_keys "
                    "(id, access_key, name, is_custom, user_id, owner_principal_id, deleted_at) "
                    "VALUES (1, 'synthetic', 'fixture', 0, 2, 3, '2026-12-31 00:00:00')"
                )
            )
        command.downgrade(config, previous)
        command.upgrade(config, "f4c3b7e20d19")
        with engine.connect() as connection:
            assert _schema(connection) == (EXPECTED_COLUMNS, EXPECTED_INDEXES)
            assert connection.execute(
                sa.text("SELECT id, owner_principal_id FROM deleted_api_keys")
            ).one() == (1, 3)
            assert connection.exec_driver_sql(
                "SELECT api_key_id FROM video_usage_jobs WHERE id=1"
            ).one() == (1,)
    finally:
        engine.dispose()


def test_forward_revision_repairs_missing_index_without_replacing_table():
    module = _migration_module()
    revision = ScriptDirectory.from_config(_migration_config()).get_revision(
        "f4c3b7e20d19"
    )
    assert revision.down_revision == "a5c9d0e3b7f1"
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            with Operations.context(MigrationContext.configure(connection)):
                module._upgrade_deleted_api_keys()
                connection.exec_driver_sql(
                    "CREATE TABLE video_usage_jobs (id INTEGER PRIMARY KEY)"
                )
                connection.exec_driver_sql("DROP INDEX ix_deleted_api_keys_access_key")
                revision.module.upgrade()
                revision.module.upgrade()
                assert _schema(connection) == (EXPECTED_COLUMNS, EXPECTED_INDEXES)
    finally:
        engine.dispose()
