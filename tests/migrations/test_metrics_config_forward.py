"""Check the reconciliation for existing and newly bootstrapped databases."""

from datetime import datetime, timezone
from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import sqlalchemy as sa
import pytest

from tokenflash.schemas.metrics_config import MetricsConfig


@pytest.mark.parametrize("already_created", [False, True])
def test_metrics_config_reconciliation_retains_configuration(already_created):
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "tokenflash/migrations"),
    )
    script = ScriptDirectory.from_config(config)
    revision = script.get_revision("c8f3a7b2e1d9")
    assert revision.down_revision == "b79f6c102ad3"
    heads = script.get_heads()
    assert len(heads) == 1
    assert revision.revision in {
        item.revision for item in script.iterate_revisions(heads[0], "base")
    }
    engine = sa.create_engine("sqlite://")
    table = MetricsConfig.__table__
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            if already_created:
                script.get_revision("b6e37a509d24").module._upgrade_metrics_config()
            revision.module.upgrade()
            conn.execute(
                table.insert().values(
                    id=1,
                    config={"mapping": ["metric"]},
                    updated_at=datetime.now(timezone.utc),
                )
            )
            revision.module.upgrade()
            revision.module.downgrade()
            assert conn.execute(sa.select(table.c.config)).scalar_one() == {
                "mapping": ["metric"]
            }
