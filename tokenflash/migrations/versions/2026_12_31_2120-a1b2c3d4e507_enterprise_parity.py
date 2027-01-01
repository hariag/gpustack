"""Add rate limit window_seconds, billing api_key_id, and cost_center_assignments.

Revision ID: a1b2c3d4e507
Revises: a1b2c3d4e506
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import column_exists, index_exists, table_exists
from tokenflash.schemas.common import UTCDateTime

revision = "a1b2c3d4e507"
down_revision = "a1b2c3d4e506"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not column_exists("rate_limit_policies", "window_seconds"):
        op.add_column(
            "rate_limit_policies",
            sa.Column(
                "window_seconds", sa.Integer(), nullable=False, server_default="60"
            ),
        )
    if not column_exists("billing_line_items", "api_key_id"):
        op.add_column(
            "billing_line_items",
            sa.Column("api_key_id", sa.Integer(), nullable=True),
        )
    if not index_exists("billing_line_items", "ix_billing_line_items_api_key_id"):
        op.create_index(
            "ix_billing_line_items_api_key_id",
            "billing_line_items",
            ["api_key_id"],
        )
    if not table_exists("cost_center_assignments"):
        op.create_table(
            "cost_center_assignments",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("owner_principal_id", sa.Integer(), nullable=True),
            sa.Column("cost_center_id", sa.Integer(), nullable=False),
            sa.Column("scope_type", sa.String(length=32), nullable=False),
            sa.Column("target_ref", sa.String(length=191), nullable=False),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
            sa.UniqueConstraint(
                "owner_principal_id",
                "scope_type",
                "target_ref",
                name="uq_cost_center_assignments_scope",
            ),
        )
        op.create_index(
            "ix_cost_center_assignments_owner_principal_id",
            "cost_center_assignments",
            ["owner_principal_id"],
        )
        op.create_index(
            "ix_cost_center_assignments_cost_center_id",
            "cost_center_assignments",
            ["cost_center_id"],
        )


def downgrade() -> None:
    if table_exists("cost_center_assignments"):
        op.drop_table("cost_center_assignments")
    if index_exists("billing_line_items", "ix_billing_line_items_api_key_id"):
        op.drop_index(
            "ix_billing_line_items_api_key_id", table_name="billing_line_items"
        )
    if column_exists("billing_line_items", "api_key_id"):
        op.drop_column("billing_line_items", "api_key_id")
    if column_exists("rate_limit_policies", "window_seconds"):
        op.drop_column("rate_limit_policies", "window_seconds")
