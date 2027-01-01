from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory


def test_both_registration_fields_upgrade_and_rollback_without_truncation():
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "tokenflash/migrations"),
    )
    scripts = ScriptDirectory.from_config(config)
    rev = scripts.get_revision("ec7b156d92af")
    assert rev.down_revision == "d94a68ec40bf"
    engine = sa.create_engine("sqlite://")
    fields = {"workers": "token", "clusters": "registration_token"}
    with engine.begin() as conn:

        def sizes():
            return [
                sa.inspect(conn).get_columns(table)[1]["type"].length
                for table in fields
            ]

        for table, field in fields.items():
            conn.execute(
                sa.text(
                    f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, {field} VARCHAR(58))"
                )
            )
            conn.execute(sa.text(f"INSERT INTO {table} VALUES (1,:v)"), {"v": "a" * 58})
        with Operations.context(MigrationContext.configure(conn)):
            rev.module.upgrade()
            rev.module.upgrade()
            assert sizes() == [128, 128]
            conn.execute(
                sa.text("UPDATE workers SET token=:value"), {"value": "t" * 60}
            )
            with pytest.raises(RuntimeError, match="Restore"):
                rev.module.downgrade()
            assert sizes() == [128, 128]
            assert conn.scalar(sa.text("SELECT length(token) FROM workers")) == 60
            conn.execute(
                sa.text("UPDATE workers SET token=:value"), {"value": "a" * 58}
            )
            rev.module.downgrade()
            rev.module.downgrade()
            assert sizes() == [58, 58]
            for table, field in fields.items():
                assert conn.scalar(sa.text(f"SELECT {field} FROM {table}")) == "a" * 58
