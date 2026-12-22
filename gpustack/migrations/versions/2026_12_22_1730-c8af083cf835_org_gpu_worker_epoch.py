"""Persist organization GPU Worker registration epochs without activating them."""

import sqlalchemy as sa
from alembic import op

revision = "c8af083cf835"
down_revision = "c4fd021faf10"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "org_gpu_worker_epoch",
        sa.Column("worker_id", sa.BigInteger(), primary_key=True),
        sa.Column("epoch", sa.String(64), primary_key=True),
        sa.Column("org_id", sa.BigInteger(), nullable=False),
        sa.Column("cluster_id", sa.BigInteger(), nullable=False),
        sa.Column("worker_principal_id", sa.BigInteger(), nullable=False),
        sa.Column("server_boot_id", sa.String(64), nullable=False),
        sa.Column("challenge_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("expires_at > created_at"),
        sa.CheckConstraint(
            "confirmed_at IS NULL OR "
            "(confirmed_at >= created_at AND confirmed_at <= expires_at)"
        ),
        sa.CheckConstraint("retired_at IS NULL OR retired_at >= created_at"),
    )
    op.create_index(
        "ux_org_gpu_worker_epoch_current",
        "org_gpu_worker_epoch",
        ["worker_id"],
        unique=True,
        postgresql_where=sa.text("retired_at IS NULL"),
        sqlite_where=sa.text("retired_at IS NULL"),
    )


def downgrade():
    if op.get_bind().execute(
        sa.text("SELECT 1 FROM org_gpu_worker_epoch LIMIT 1")
    ).first():
        raise RuntimeError("Refusing to discard organization GPU Worker epochs")
    op.drop_index("ux_org_gpu_worker_epoch_current", table_name="org_gpu_worker_epoch")
    op.drop_table("org_gpu_worker_epoch")
