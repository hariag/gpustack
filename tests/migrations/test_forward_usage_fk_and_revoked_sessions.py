from pathlib import Path
from unittest.mock import MagicMock

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import sqlalchemy as sa


def _scripts():
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "tokenflash/migrations"),
    )
    return ScriptDirectory.from_config(config)


def test_forward_revision_is_linear_and_reaches_old_fork_head():
    scripts = _scripts()
    heads = scripts.get_heads()
    assert len(heads) == 1
    assert "b79f6c102ad3" in {
        revision.revision for revision in scripts.iterate_revisions(heads[0], "base")
    }
    assert scripts.get_revision("b79f6c102ad3").down_revision == "a8269a50f211"


def test_forward_revocation_preserves_existing_data_and_index():
    module = _scripts().get_revision("b79f6c102ad3").module
    engine = sa.create_engine("sqlite://")
    with engine.connect() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
            conn.execute(
                sa.text(
                    "INSERT INTO revoked_sessions (sid, expires_at) "
                    "VALUES ('synthetic-session', '2030-01-01 00:00:00')"
                )
            )
            module.upgrade()
            module.downgrade()
            assert (
                conn.execute(sa.text("SELECT sid FROM revoked_sessions")).scalar()
                == "synthetic-session"
            )
            assert {
                idx["name"] for idx in sa.inspect(conn).get_indexes("revoked_sessions")
            } == {"ix_revoked_sessions_expires_at"}


def test_forward_mysql_reconciles_only_usage_foreign_keys(monkeypatch):
    module = _scripts().get_revision("b79f6c102ad3").module
    ops = MagicMock()
    bind = ops.get_bind.return_value
    bind.dialect.name = "mysql"
    bind.execute.return_value.scalars.return_value = iter(
        ["ix_revoked_sessions_expires_at"]
    )
    monkeypatch.setattr(module, "op", ops)
    monkeypatch.setattr(
        module,
        "table_exists",
        lambda table: table in {"model_usages", "revoked_sessions"},
    )
    foreign_keys = MagicMock(return_value=["fk_route", "fk_model"])
    monkeypatch.setattr(module, "foreign_key_names", foreign_keys)
    module.upgrade()
    foreign_keys.assert_called_once_with("model_usages")
    assert [item.args for item in ops.drop_constraint.call_args_list] == [
        ("fk_route", "model_usages"),
        ("fk_model", "model_usages"),
    ]
    assert all(
        item.kwargs == {"type_": "foreignkey"}
        for item in ops.drop_constraint.call_args_list
    )
    ops.create_table.assert_not_called()
    ops.batch_alter_table.assert_not_called()
