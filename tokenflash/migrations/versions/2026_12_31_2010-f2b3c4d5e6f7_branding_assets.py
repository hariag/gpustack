"""Create branding_assets table for HA-safe white-label assets.

Revision ID: f2b3c4d5e6f7
Revises: e1a2b3c4d5e6
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from tokenflash.migrations.utils import table_exists
from tokenflash.schemas.common import UTCDateTime

revision = "f2b3c4d5e6f7"
down_revision = "e1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if table_exists("branding_assets"):
        return
    op.create_table(
        "branding_assets",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("slot", sa.String(length=32), nullable=False),
        sa.Column("content_type", sa.String(length=64), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column(
            "data",
            sa.LargeBinary(length=16777215).with_variant(mysql.MEDIUMBLOB(), "mysql"),
            nullable=False,
        ),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index(
        "ix_branding_assets_slot",
        "branding_assets",
        ["slot"],
        unique=True,
    )


def downgrade() -> None:
    if not table_exists("branding_assets"):
        return
    op.drop_index("ix_branding_assets_slot", table_name="branding_assets")
    op.drop_table("branding_assets")
