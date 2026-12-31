"""Reconcile deleted-key attribution and persist the video creator key ID.

Revision ID: f4c3b7e20d19
Revises: a5c9d0e3b7f1
"""

from alembic import op
import sqlalchemy as sa
from sqlmodel.sql.sqltypes import AutoString

from gpustack.schemas.common import UTCDateTime

revision = "f4c3b7e20d19"
down_revision = "a5c9d0e3b7f1"
branch_labels = None
depends_on = None

_TABLE = "deleted_api_keys"
_INDEX = "ix_deleted_api_keys_access_key"
_VIDEO_TABLE = "video_usage_jobs"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(_TABLE):
        op.create_table(
            _TABLE,
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
            sa.Column("access_key", AutoString(), nullable=False),
            sa.Column("name", AutoString(), nullable=False),
            sa.Column("is_custom", sa.Boolean(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("owner_principal_id", sa.Integer(), nullable=True),
            sa.Column("deleted_at", UTCDateTime(), nullable=False),
        )
        op.create_index(_INDEX, _TABLE, ["access_key"], unique=False)
    elif not any(index["name"] == _INDEX for index in inspector.get_indexes(_TABLE)):
        op.create_index(_INDEX, _TABLE, ["access_key"], unique=False)
    # Existing jobs predate immutable key IDs; do not infer their creator.
    columns = sa.inspect(op.get_bind()).get_columns(_VIDEO_TABLE)
    if not any(column["name"] == "api_key_id" for column in columns):
        op.add_column(
            _VIDEO_TABLE, sa.Column("api_key_id", sa.Integer(), nullable=True)
        )


def downgrade() -> None:
    # Keep attribution evidence through a rolling rollback; old code ignores
    # the table, and a subsequent forward migration is harmless.
    pass
