"""Apply additive GPU and load-balancing columns on already migrated forks.

The upstream bundle also creates these columns for new installations. Fork
databases already stamped at the dashboard reconciliation revision will not
execute that bundle again.

Revision ID: ad0c2852d173
Revises: e4bb013a720b
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import column_exists, table_exists

revision = 'ad0c2852d173'
down_revision = 'e4bb013a720b'
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table, name in (
        ('workers', 'gpu_device_configs'),
        ('model_route_targets', 'groups'),
    ):
        if table_exists(table) and not column_exists(table, name):
            op.add_column(table, sa.Column(name, sa.JSON(), nullable=True))


def downgrade() -> None:
    # This build's original bundle also owns the columns. Keep configurations
    # and route membership on a step back to the preceding fork revision.
    pass
