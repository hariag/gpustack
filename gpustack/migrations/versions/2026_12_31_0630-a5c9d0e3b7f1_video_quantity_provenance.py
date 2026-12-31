"""Record server-derived async video quantity provenance on both audit tables.

No historical backfill or monetary changes. Older rows remain NULL.

Revision ID: a5c9d0e3b7f1
Revises: b1d0e634a7c2
"""

from alembic import op
import sqlalchemy as sa

revision = "a5c9d0e3b7f1"
down_revision = "b1d0e634a7c2"
branch_labels = None
depends_on = None

_TABLES = ("model_usage_details", "model_usage_details_archive")
_COLUMN = "video_quantity_provenance"


def upgrade() -> None:
    for table in _TABLES:
        columns = sa.inspect(op.get_bind()).get_columns(table)
        if not any(column["name"] == _COLUMN for column in columns):
            op.add_column(
                table, sa.Column(_COLUMN, sa.JSON(none_as_null=True), nullable=True)
            )


def downgrade() -> None:
    # Provenance is non-reconstructable audit evidence. Retain it on rollback
    # rather than erase the recorded source. Reapplying upgrade is harmless.
    pass
