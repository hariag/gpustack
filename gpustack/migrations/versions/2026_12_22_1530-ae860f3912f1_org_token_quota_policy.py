"""Add revisioned token quota management without assuming empty legacy ledgers."""

from alembic import op
import sqlalchemy as sa

revision = "ae860f3912f1"
down_revision = "b7c42d119a60"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "org_token_quota_policy",
        sa.Column("org_id", sa.BigInteger(), primary_key=True),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("limit_units", sa.BigInteger(), nullable=False),
        sa.Column("updated_by", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("revision > 0 AND limit_units >= 0"),
    )


def downgrade():
    if op.get_bind().execute(
        sa.text("SELECT 1 FROM org_token_quota_policy LIMIT 1")
    ).scalar_one_or_none() is not None:
        raise RuntimeError("Refusing to discard organization token quota policy")
    op.drop_table("org_token_quota_policy")
