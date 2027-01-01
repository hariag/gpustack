"""Reconcile runner override nullability for databases already at the bundle.

An earlier revision relaxes these columns before the bundle. A database
that was already at the bundle skips that earlier revision on upgrade.

Revision ID: d3a42ec7b6f1
Revises: ad0c2852d173
"""

from alembic import op
import sqlalchemy as sa
from sqlmodel.sql.sqltypes import AutoString

from tokenflash.migrations.utils import table_exists

revision = "d3a42ec7b6f1"
down_revision = "ad0c2852d173"
branch_labels = None
depends_on = None

_TABLE = "runner_override_entries"
_OPTIONAL_STRINGS = {
    "backend_version",
    "original_backend_version",
    "backend_variant",
}


def upgrade() -> None:
    if not table_exists(_TABLE):
        return
    columns = sa.inspect(op.get_bind()).get_columns(_TABLE)
    required = [
        col["name"]
        for col in columns
        if col["name"] in _OPTIONAL_STRINGS and not col.get("nullable", True)
    ]
    if not required:
        return
    with op.batch_alter_table(_TABLE) as batch:
        for name in required:
            batch.alter_column(name, existing_type=AutoString(), nullable=True)


def downgrade() -> None:
    # The parent graph already has this invariant on fresh installs.
    # Keep nulls intact; the earlier 4c8a91e2f30b owns a full downgrade.
    pass
