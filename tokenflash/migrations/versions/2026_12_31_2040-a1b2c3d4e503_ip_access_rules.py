"""Create ip_access_rules table for three-tier inbound IP access control.

Revision ID: a1b2c3d4e503
Revises: a1b2c3d4e502
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import table_exists
from tokenflash.schemas.common import UTCDateTime

revision = "a1b2c3d4e503"
down_revision = "a1b2c3d4e502"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if table_exists("ip_access_rules"):
        return
    op.create_table(
        "ip_access_rules",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("scope_type", sa.String(length=32), nullable=False),
        sa.Column("scope_id", sa.Integer(), nullable=True),
        sa.Column("owner_principal_id", sa.Integer(), nullable=True),
        sa.Column("rule_type", sa.String(length=16), nullable=False),
        sa.Column("cidr", sa.String(length=64), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("deleted_at", UTCDateTime(), nullable=True),
    )
    op.create_index(
        "ix_ip_access_rules_scope", "ip_access_rules", ["scope_type", "scope_id"]
    )
    op.create_index(
        "ix_ip_access_rules_owner_principal_id",
        "ip_access_rules",
        ["owner_principal_id"],
    )


def downgrade() -> None:
    if table_exists("ip_access_rules"):
        op.drop_table("ip_access_rules")
