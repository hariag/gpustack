"""Create management_audit_logs and archive tables with hash-chain columns.

Revision ID: a1b2c3d4e502
Revises: a1b2c3d4e501
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import table_exists
from tokenflash.schemas.common import UTCDateTime

revision = "a1b2c3d4e502"
down_revision = "a1b2c3d4e501"
branch_labels = None
depends_on = None


def _audit_columns(autoincrement: bool) -> list[sa.Column]:
    return [
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            primary_key=True,
            autoincrement=autoincrement,
        ),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("actor_name", sa.String(length=255), nullable=True),
        sa.Column("actor_kind", sa.String(length=32), nullable=True),
        sa.Column("actor_ip", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("api_key_id", sa.Integer(), nullable=True),
        sa.Column("api_key_name", sa.String(length=255), nullable=True),
        sa.Column("tenant_principal_id", sa.Integer(), nullable=True),
        sa.Column("tenant_name", sa.String(length=255), nullable=True),
        sa.Column("resource_type", sa.String(length=64), nullable=True),
        sa.Column("resource_id", sa.String(length=128), nullable=True),
        sa.Column("resource_name", sa.String(length=255), nullable=True),
        sa.Column("http_method", sa.String(length=16), nullable=False),
        sa.Column("request_path", sa.String(length=512), nullable=False),
        sa.Column("request_id", sa.String(length=128), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("result", sa.String(length=32), nullable=False),
        sa.Column("before_redacted", sa.JSON(), nullable=True),
        sa.Column("after_redacted", sa.JSON(), nullable=True),
        sa.Column("seal_id", sa.Integer(), nullable=True),
        sa.Column("prev_hash", sa.String(length=64), nullable=True),
        sa.Column("entry_hash", sa.String(length=64), nullable=True),
    ]


def upgrade() -> None:
    for table, autoinc in (
        ("management_audit_logs", True),
        ("management_audit_logs_archive", False),
    ):
        if table_exists(table):
            continue
        op.create_table(table, *_audit_columns(autoinc))
        op.create_index(f"ix_{table}_created_at", table, ["created_at"])
        op.create_index(f"ix_{table}_action", table, ["action"])
        op.create_index(f"ix_{table}_category", table, ["category"])
        op.create_index(
            f"ix_{table}_tenant_principal_id", table, ["tenant_principal_id"]
        )
        op.create_index(f"ix_{table}_result", table, ["result"])
        op.create_index(f"ix_{table}_entry_hash", table, ["entry_hash"])


def downgrade() -> None:
    for table in ("management_audit_logs_archive", "management_audit_logs"):
        if table_exists(table):
            op.drop_table(table)
