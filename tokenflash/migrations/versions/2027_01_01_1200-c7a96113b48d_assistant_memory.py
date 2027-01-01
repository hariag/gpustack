"""Add private, expiring assistant preferences independently of enterprise billing.

Revision ID: c7a96113b48d
Revises: a1b2c3d4e507
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import table_exists, index_exists
from tokenflash.schemas.common import UTCDateTime

revision = "c7a96113b48d"
down_revision = "a1b2c3d4e507"
branch_labels = None
depends_on = None

_TABLE = "assistant_memories"
_INDEX = "ix_assistant_memories_expires_at"


def upgrade() -> None:
    if not table_exists(_TABLE):
        op.create_table(
            _TABLE,
            sa.Column(
                "user_id", sa.Integer(), sa.ForeignKey("principals.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "space_id", sa.Integer(), sa.ForeignKey("principals.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("role", sa.String(length=32), nullable=False),
            sa.Column("revision", sa.String(length=36), nullable=False),
            sa.Column("value", sa.JSON(), nullable=False),
            sa.Column("expires_at", UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("user_id", "space_id", "role"),
        )
    if not index_exists(_TABLE, _INDEX):
        op.create_index(_INDEX, _TABLE, ["expires_at"])


def downgrade() -> None:
    if table_exists(_TABLE):
        op.drop_table(_TABLE)
