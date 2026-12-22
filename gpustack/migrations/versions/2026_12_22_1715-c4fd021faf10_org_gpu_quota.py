"""Store opt-in byte limits and physical placement generation footprints."""

import sqlalchemy as sa
from alembic import op

revision = "c4fd021faf10"
down_revision = "ae860f3912f1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "org_gpu_quota_policy",
        sa.Column("org_id", sa.BigInteger(), primary_key=True),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("limit_bytes", sa.BigInteger(), nullable=False),
        sa.Column("updated_by", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("revision > 0 AND limit_bytes >= 0"),
    )
    op.create_table(
        "org_gpu_quota_lease",
        sa.Column("org_id", sa.BigInteger(), primary_key=True),
        sa.Column("lease_id", sa.String(64), primary_key=True),
        sa.Column("model_id", sa.BigInteger(), nullable=False),
        sa.Column("cluster_id", sa.BigInteger(), nullable=False),
        sa.Column("reserved_bytes", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("reserved_bytes > 0"),
        sa.CheckConstraint("released_at IS NULL OR released_at >= created_at"),
    )
    op.create_index(
        "ix_org_gpu_quota_lease_release", "org_gpu_quota_lease", ["org_id", "released_at"]
    )
    op.create_table(
        "org_gpu_quota_member",
        sa.Column("org_id", sa.BigInteger(), primary_key=True),
        sa.Column("lease_id", sa.String(64), primary_key=True),
        sa.Column("model_instance_id", sa.BigInteger(), primary_key=True),
        sa.Column("placement_generation", sa.BigInteger(), nullable=False),
        sa.Column("worker_id", sa.BigInteger(), nullable=False),
        sa.Column("worker_generation", sa.String(128), nullable=False),
        sa.Column("footprint", sa.JSON(), nullable=False),
        sa.Column("stop_confirmed_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["org_id", "lease_id"], ["org_gpu_quota_lease.org_id", "org_gpu_quota_lease.lease_id"]
        ),
        sa.CheckConstraint("placement_generation > 0"),
        sa.UniqueConstraint("model_instance_id", "placement_generation"),
    )


def downgrade():
    connection = op.get_bind()
    for table in ("org_gpu_quota_lease", "org_gpu_quota_policy"):
        if connection.execute(sa.select(1).select_from(sa.table(table)).limit(1)).first():
            raise RuntimeError("Refusing to discard organization GPU quota records")
    op.drop_table("org_gpu_quota_member")
    op.drop_index("ix_org_gpu_quota_lease_release", table_name="org_gpu_quota_lease")
    op.drop_table("org_gpu_quota_lease")
    op.drop_table("org_gpu_quota_policy")
