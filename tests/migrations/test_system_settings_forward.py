"""Forward settings migration must preserve existing settings and secrets."""

from datetime import datetime, timezone
from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import sqlalchemy as sa
import pytest

from tokenflash.schemas.system_settings import SystemSetting


@pytest.mark.parametrize("already_created", [False, True])
def test_system_settings_reconciliation_retains_settings(already_created):
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "tokenflash/migrations"),
    )
    script = ScriptDirectory.from_config(config)
    revision = script.get_revision("9d4a2b7c6e10")
    assert revision.down_revision == "c8f3a7b2e1d9"
    assert len(script.get_heads()) == 1
    assert revision.revision in {
        item.revision
        for item in script.iterate_revisions(script.get_heads()[0], "base")
    }
    engine = sa.create_engine("sqlite://")
    table = SystemSetting.__table__
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            if already_created:
                script.get_revision("b6e37a509d24").module._create_system_settings()
            revision.module.upgrade()
            conn.execute(
                table.insert().values(
                    key="synthetic-config",
                    format_version=1,
                    revision=7,
                    value={"enabled": False, "fixture": "preserve"},
                    encrypted_secrets="synthetic-ciphertext",
                    suspended=True,
                    updated_by=42,
                    updated_at=datetime.now(timezone.utc),
                )
            )
            revision.module.upgrade()
            revision.module.downgrade()
            row = conn.execute(sa.select(table)).mappings().one()
            assert row["value"] == {"enabled": False, "fixture": "preserve"}
            assert row["encrypted_secrets"] == "synthetic-ciphertext"
            assert row["revision"] == 7
            assert row["suspended"] is True
            assert row["updated_by"] == 42
