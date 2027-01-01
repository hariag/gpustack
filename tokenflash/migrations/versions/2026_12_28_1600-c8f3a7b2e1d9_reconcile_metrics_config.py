"""Reconcile shared metrics configuration for already-upgraded fork databases.

Fresh installs visit the updated b6e37a509d24. Existing fork databases
may already be at b79f6c102ad3, where that historical revision will not
run again. Create the same table if absent without replacing existing
configuration.
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import table_exists
from tokenflash.schemas.common import UTCDateTime

revision = "c8f3a7b2e1d9"
down_revision = "b79f6c102ad3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not table_exists("metrics_configs"):
        op.create_table(
            "metrics_configs",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("config", sa.JSON(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )


def downgrade() -> None:
    # The historical parent schema now includes this table. A rollback of
    # the reconciliation alone must retain existing metrics mappings.
    pass
