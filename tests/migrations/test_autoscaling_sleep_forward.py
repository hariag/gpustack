"""Already-upgraded SQLite schema and repeat-forward controls."""

import importlib

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
import sqlalchemy as sa

migration = importlib.import_module(
    "gpustack.migrations.versions."
    "2026_12_31_1245-e73a9f6c0b21_autoscaling_sleep_forward"
)


@pytest.mark.parametrize("existing", [False, True])
def test_forward_migration_preserves_rows_and_can_repeat(existing):
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE models (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL)"
        )
        conn.exec_driver_sql(
            "CREATE TABLE model_instances (id INTEGER PRIMARY KEY, model_id INTEGER,"
            " state VARCHAR(16) NOT NULL)"
        )
        conn.exec_driver_sql("INSERT INTO models VALUES (7, 'keep')")
        conn.exec_driver_sql("INSERT INTO model_instances VALUES (11, 7, 'RUNNING')")
        with Operations.context(MigrationContext.configure(conn)):
            if existing:
                # Fresh candidate layout: forward revision must be harmless.
                migration.upgrade()
                conn.exec_driver_sql("UPDATE models SET resource_pool_id='pool-keep'")
                conn.exec_driver_sql("UPDATE model_instances SET sleep_status='{}'")
            migration.upgrade()
            migration.upgrade()
            assert conn.exec_driver_sql("SELECT id,name FROM models").one() == (
                7,
                "keep",
            )
            assert conn.exec_driver_sql(
                "SELECT id,model_id,state FROM model_instances"
            ).one() == (11, 7, "RUNNING")
            assert conn.exec_driver_sql(
                "SELECT resource_pool_id FROM models"
            ).scalar() == ("pool-keep" if existing else None)
            assert conn.exec_driver_sql(
                "SELECT sleep_status FROM model_instances"
            ).scalar() == ("{}" if existing else None)
            conn.exec_driver_sql("UPDATE model_instances SET state='SLEEPING'")
            assert (
                conn.exec_driver_sql("SELECT state FROM model_instances").scalar()
                == "SLEEPING"
            )
            with pytest.raises(RuntimeError, match="verified snapshot"):
                migration.downgrade()
            assert (
                conn.exec_driver_sql("SELECT state FROM model_instances").scalar()
                == "SLEEPING"
            )
    engine.dispose()


def test_partial_schema_fails_before_mutating_models():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE models (id INTEGER PRIMARY KEY)")
        with Operations.context(MigrationContext.configure(conn)):
            with pytest.raises(RuntimeError, match="Missing required"):
                migration.upgrade()
        assert [c["name"] for c in sa.inspect(conn).get_columns("models")] == ["id"]
    engine.dispose()
