"""Reconcile system settings for databases already on a fork revision.

The upstream pre-release bundle adds this table to b6e37a509d24. That
historical revision cannot rerun on an already-upgraded fork. Create it
idempotently and do not overwrite or erase existing setting values.

Revision ID: 9d4a2b7c6e10
Revises: c8f3a7b2e1d9
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from tokenflash.migrations.utils import table_exists

revision = "9d4a2b7c6e10"
down_revision = "c8f3a7b2e1d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if table_exists("system_settings"):
        return
    op.create_table(
        "system_settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("format_version", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column(
            "encrypted_secrets",
            sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql"),
            nullable=True,
        ),
        sa.Column("suspended", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.TIMESTAMP(), nullable=False),
    )


def downgrade() -> None:
    # The parent historical bundle now defines the table; do not drop
    # persisted configuration on a rollback of this reconciliation alone.
    pass
