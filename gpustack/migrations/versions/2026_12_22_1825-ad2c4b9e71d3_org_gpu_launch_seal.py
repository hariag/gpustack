"""Store immutable launch seals independently of GPU accounting leases."""

import sqlalchemy as sa
from alembic import op

revision = "ad2c4b9e71d3"
down_revision = "c8af083cf835"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "org_gpu_launch_seal",
        sa.Column("org_id", sa.BigInteger(), primary_key=True),
        sa.Column("lease_id", sa.String(64), primary_key=True),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["org_id", "lease_id"],
            ["org_gpu_quota_lease.org_id", "org_gpu_quota_lease.lease_id"],
        ),
    )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM org_gpu_launch_seal LIMIT 1")).first():
        raise RuntimeError("Refusing to discard organization GPU launch seals")
    op.drop_table("org_gpu_launch_seal")
