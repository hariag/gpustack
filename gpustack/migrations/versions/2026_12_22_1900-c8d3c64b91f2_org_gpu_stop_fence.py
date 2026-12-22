"""Persist stop fences and immutable release receipts for protected GPU leases."""

import sqlalchemy as sa
from alembic import op

revision = "c8d3c64b91f2"
down_revision = "b4359fca6624"
branch_labels = None
depends_on = None
TABLE = "org_gpu_stop_fence"


def upgrade():
    op.create_table(
        TABLE,
        sa.Column("org_id", sa.BigInteger(), primary_key=True),
        sa.Column("lease_id", sa.String(64), primary_key=True),
        sa.Column("fence_id", sa.String(32), nullable=False, unique=True),
        sa.Column("roster", sa.JSON(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("receipt", sa.JSON(none_as_null=True)),
        sa.ForeignKeyConstraint(
            ["org_id", "lease_id"],
            ["org_gpu_quota_lease.org_id", "org_gpu_quota_lease.lease_id"],
        ),
        sa.CheckConstraint(
            "(completed_at IS NULL) = (receipt IS NULL)", name="ck_org_gpu_stop_complete"
        ),
    )


def downgrade():
    binding = op.get_bind()
    if binding.execute(sa.text("SELECT 1 FROM org_gpu_stop_fence LIMIT 1")).first():
        raise RuntimeError("Refusing to discard GPU stop fences or release receipts")
    op.drop_table(TABLE)
