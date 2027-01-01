"""Reconcile upstream schema changes for already-upgraded fork databases.

Fresh installations visit d2f7b81c4e60 and the updated b6e37a509d24.
Existing fork databases may already be at a8269a50f211, so neither
historical revision will run again. Perform the same narrowly scoped,
idempotent operations as a forward migration.
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import foreign_key_names, index_exists, table_exists
from tokenflash.schemas.common import UTCDateTime

revision = "b79f6c102ad3"
down_revision = "a8269a50f211"
branch_labels = None
depends_on = None

_USAGE_TABLE = "model_usages"
_SESSION_TABLE = "revoked_sessions"
_SESSION_INDEX = "ix_revoked_sessions_expires_at"


def _session_index_exists() -> bool:
    bind = op.get_bind()
    if bind.dialect.name == "mysql":
        rows = bind.execute(
            sa.text(
                "SELECT DISTINCT INDEX_NAME FROM information_schema.STATISTICS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :table_name"
            ),
            {"table_name": _SESSION_TABLE},
        )
        return _SESSION_INDEX in set(rows.scalars())
    return index_exists(_SESSION_TABLE, _SESSION_INDEX)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "mysql" and table_exists(_USAGE_TABLE):
        for name in foreign_key_names(_USAGE_TABLE):
            op.drop_constraint(name, _USAGE_TABLE, type_="foreignkey")

    preexisting = table_exists(_SESSION_TABLE)
    if not preexisting:
        op.create_table(
            _SESSION_TABLE,
            sa.Column("sid", sa.String(length=64), nullable=False),
            sa.Column("expires_at", UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("sid"),
        )
    if not preexisting or not _session_index_exists():
        with op.batch_alter_table(_SESSION_TABLE, schema=None) as batch_op:
            batch_op.create_index(_SESSION_INDEX, ["expires_at"], unique=False)


def downgrade() -> None:
    # Do not undo repairs that are also part of the historical parent schema.
    # In particular, never discard the logout denylist when rolling back this
    # reconciliation alone.
    pass
