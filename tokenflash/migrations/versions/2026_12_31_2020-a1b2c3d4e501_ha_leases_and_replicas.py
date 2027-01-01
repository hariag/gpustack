"""Create ha_leases and server_replicas tables for control-plane HA.

Revision ID: a1b2c3d4e501
Revises: f2b3c4d5e6f7
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import table_exists
from tokenflash.schemas.common import UTCDateTime

revision = "a1b2c3d4e501"
down_revision = "f2b3c4d5e6f7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not table_exists("ha_leases"):
        op.create_table(
            "ha_leases",
            sa.Column("name", sa.String(length=64), primary_key=True),
            sa.Column("leader_id", sa.String(length=128), nullable=False),
            sa.Column("hostname", sa.String(length=255), nullable=False),
            sa.Column("advertise_url", sa.String(length=512), nullable=True),
            sa.Column("term", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("acquired_at", UTCDateTime(), nullable=False),
            sa.Column("expires_at", UTCDateTime(), nullable=False),
        )
    if not table_exists("server_replicas"):
        op.create_table(
            "server_replicas",
            sa.Column("instance_id", sa.String(length=128), primary_key=True),
            sa.Column("hostname", sa.String(length=255), nullable=False),
            sa.Column("role", sa.String(length=32), nullable=False),
            sa.Column("advertise_address", sa.String(length=512), nullable=True),
            sa.Column("version", sa.String(length=64), nullable=False),
            sa.Column("coordinator", sa.String(length=32), nullable=False),
            sa.Column(
                "db_ready", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column("started_at", UTCDateTime(), nullable=False),
            sa.Column("last_heartbeat_at", UTCDateTime(), nullable=False),
        )


def downgrade() -> None:
    if table_exists("server_replicas"):
        op.drop_table("server_replicas")
    if table_exists("ha_leases"):
        op.drop_table("ha_leases")
