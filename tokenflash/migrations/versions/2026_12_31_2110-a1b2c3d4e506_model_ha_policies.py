"""Add placement, inference_health_check, and failover_policy columns to models.

Revision ID: a1b2c3d4e506
Revises: a1b2c3d4e505
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import column_exists
from tokenflash.schemas.common import JSON

revision = "a1b2c3d4e506"
down_revision = "a1b2c3d4e505"
branch_labels = None
depends_on = None

_COLUMNS = ("placement", "inference_health_check", "failover_policy")


def upgrade() -> None:
    for col_name in _COLUMNS:
        if not column_exists("models", col_name):
            op.add_column("models", sa.Column(col_name, JSON(), nullable=True))


def downgrade() -> None:
    for col_name in reversed(_COLUMNS):
        if column_exists("models", col_name):
            op.drop_column("models", col_name)
