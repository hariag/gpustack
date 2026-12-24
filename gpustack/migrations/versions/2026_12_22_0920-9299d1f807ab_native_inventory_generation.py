"""Private native inventory generation and replay fence.

Revision ID: 9299d1f807ab
Revises: ad0c2852d173
"""
from alembic import op
import sqlalchemy as sa

revision = "9299d1f807ab"
down_revision = "ad0c2852d173"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "worker_native_inventory_generations",
        sa.Column(
            "worker_id",
            sa.Integer(),
            sa.ForeignKey("workers.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("generation", sa.String(36), nullable=False),
        sa.Column("capability_digest", sa.String(64), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("process_incarnation", sa.String(36), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("worker_native_inventory_generations")
