"""Real enum + column reconciliation, only isolated local CI services."""

from importlib import import_module
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url

PREVIOUS = "f4c3b7e20d19"
TARGET = "e73a9f6c0b21"
OLD = (
    "INITIALIZING",
    "PENDING",
    "STARTING",
    "RUNNING",
    "SCHEDULED",
    "ERROR",
    "DOWNLOADING",
    "ANALYZING",
    "UNREACHABLE",
)
BUNDLE = (
    "gpustack.migrations.versions."
    "2026_11_26_1000-b6e37a509d24_v2_4_0_database_changes"
)
FORWARD = (
    "gpustack.migrations.versions."
    "2026_12_31_1245-e73a9f6c0b21_autoscaling_sleep_forward"
)


@pytest.mark.parametrize(
    "env,driver",
    [
        ("GPUSTACK_TEST_SLEEP_PG", "postgresql+psycopg2"),
        ("GPUSTACK_TEST_SLEEP_MYSQL", "mysql+pymysql"),
    ],
)
def test_sleep_forward_uses_actual_native_enum_and_preserves_rows(env, driver):
    raw = os.environ.get(env)
    if not raw:
        pytest.skip("requires disposable local sleep-schema DB")
    url = make_url(raw)
    assert url.drivername == driver
    assert url.host == "127.0.0.1" and url.port is not None
    assert url.database == "synthetic_sleep" and url.username == "synthetic"
    layout = os.environ.get("GPUSTACK_TEST_SLEEP_LAYOUT", "old")
    assert layout in ("old", "fresh")
    engine = sa.create_engine(url, pool_pre_ping=True)
    cfg = Config()
    cfg.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "gpustack/migrations"),
    )
    cfg.set_main_option("sqlalchemy.url", url.render_as_string(hide_password=False))
    metadata = sa.MetaData()
    models = sa.Table(
        "models",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
    )
    instances = sa.Table(
        "model_instances",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("model_id", sa.Integer(), nullable=False),
        sa.Column(
            "state", sa.Enum(*OLD, name="modelinstancestateenum"), nullable=False
        ),
    )
    try:
        with engine.begin() as conn:
            assert sa.inspect(conn).get_table_names() == []
            metadata.create_all(conn)
            conn.execute(models.insert().values(id=7, name="keep"))
            conn.execute(instances.insert().values(id=11, model_id=7, state="RUNNING"))
            if layout == "fresh":
                bundle = import_module(BUNDLE)
                with Operations.context(MigrationContext.configure(conn)):
                    bundle._upgrade_autoscaling_columns()
                    bundle._upgrade_instance_sleep()
                    bundle._upgrade_resource_pool_columns()
                conn.exec_driver_sql("UPDATE models SET resource_pool_id='pool-keep'")
                conn.exec_driver_sql("UPDATE model_instances SET boot_id='boot-keep'")
        command.stamp(cfg, PREVIOUS)
        command.upgrade(cfg, TARGET)
        command.upgrade(cfg, TARGET)
        with engine.begin() as conn:
            actual = sa.inspect(conn)
            types = {
                x["name"]: x["type"] for x in actual.get_columns("model_instances")
            }
            assert "SLEEPING" in types["state"].enums
            assert (
                conn.exec_driver_sql(
                    "SELECT version_num FROM alembic_version"
                ).scalar_one()
                == TARGET
            )
            assert conn.exec_driver_sql("SELECT id,name FROM models").one() == (
                7,
                "keep",
            )
            assert conn.exec_driver_sql(
                "SELECT id,model_id,state FROM model_instances"
            ).one() == (11, 7, "RUNNING")
            assert conn.exec_driver_sql(
                "SELECT resource_pool_id FROM models"
            ).scalar_one() == ("pool-keep" if layout == "fresh" else None)
            assert conn.exec_driver_sql(
                "SELECT boot_id FROM model_instances"
            ).scalar_one() == ("boot-keep" if layout == "fresh" else None)
            # Explicitly exercise idempotent DDL on the actual migrated DB.
            with Operations.context(MigrationContext.configure(conn)):
                import_module(FORWARD).upgrade()
            conn.exec_driver_sql("UPDATE model_instances SET state='SLEEPING'")
            assert (
                conn.exec_driver_sql("SELECT state FROM model_instances").scalar_one()
                == "SLEEPING"
            )
            with Operations.context(MigrationContext.configure(conn)):
                with pytest.raises(RuntimeError, match="verified snapshot"):
                    import_module(FORWARD).downgrade()
            assert (
                conn.exec_driver_sql("SELECT state FROM model_instances").scalar_one()
                == "SLEEPING"
            )
    finally:
        engine.dispose()
