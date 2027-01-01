"""Create billing tables (cost centers, rates, line items, invoices, budgets).

Revision ID: a1b2c3d4e505
Revises: a1b2c3d4e504
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import table_exists
from tokenflash.schemas.common import JSON, UTCDateTime

revision = "a1b2c3d4e505"
down_revision = "a1b2c3d4e504"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not table_exists("cost_centers"):
        op.create_table(
            "cost_centers",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("owner_principal_id", sa.Integer(), nullable=True),
            sa.Column("code", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=128), nullable=False),
            sa.Column("description", sa.String(length=255), nullable=True),
            sa.Column(
                "enabled", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
            sa.UniqueConstraint(
                "owner_principal_id", "code", name="uq_cost_centers_org_code"
            ),
        )
        op.create_index(
            "ix_cost_centers_owner_principal_id",
            "cost_centers",
            ["owner_principal_id"],
        )

    if not table_exists("pricing_rates"):
        op.create_table(
            "pricing_rates",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("owner_principal_id", sa.Integer(), nullable=True),
            sa.Column(
                "scope_type",
                sa.String(length=24),
                nullable=False,
                server_default="platform",
            ),
            sa.Column("scope_id", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("meter_type", sa.String(length=40), nullable=False),
            sa.Column(
                "target_key",
                sa.String(length=191),
                nullable=False,
                server_default="*",
            ),
            sa.Column("unit_scale", sa.Numeric(20, 8), nullable=False),
            sa.Column("unit_price", sa.Numeric(20, 8), nullable=False),
            sa.Column(
                "currency",
                sa.String(length=8),
                nullable=False,
                server_default="USD",
            ),
            sa.Column("effective_from", UTCDateTime(), nullable=False),
            sa.Column("effective_to", UTCDateTime(), nullable=True),
            sa.Column(
                "enabled", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
        )
        op.create_index(
            "ix_pricing_rates_owner_principal_id",
            "pricing_rates",
            ["owner_principal_id"],
        )
        op.create_index(
            "ix_pricing_rates_meter_type", "pricing_rates", ["meter_type"]
        )

    if not table_exists("billing_line_items"):
        op.create_table(
            "billing_line_items",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("source_table", sa.String(length=32), nullable=False),
            sa.Column("source_key", sa.String(length=128), nullable=False),
            sa.Column("meter_type", sa.String(length=40), nullable=False),
            sa.Column("billing_date", sa.Date(), nullable=False),
            sa.Column("owner_principal_id", sa.Integer(), nullable=True),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("cost_center_id", sa.Integer(), nullable=True),
            sa.Column("target_key", sa.String(length=191), nullable=False),
            sa.Column("resource_name", sa.String(length=255), nullable=True),
            sa.Column("raw_quantity", sa.Numeric(20, 8), nullable=False),
            sa.Column("unit_scale", sa.Numeric(20, 8), nullable=False),
            sa.Column("unit_price", sa.Numeric(20, 8), nullable=False),
            sa.Column("amount", sa.Numeric(20, 8), nullable=False),
            sa.Column(
                "currency",
                sa.String(length=8),
                nullable=False,
                server_default="USD",
            ),
            sa.Column("rate_id", sa.Integer(), nullable=True),
            sa.Column("invoice_id", sa.Integer(), nullable=True),
            sa.Column(
                "frozen", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
            sa.UniqueConstraint(
                "source_table",
                "source_key",
                "meter_type",
                name="uq_billing_line_items_source",
            ),
        )
        op.create_index(
            "ix_billing_line_items_meter_type", "billing_line_items", ["meter_type"]
        )
        op.create_index(
            "ix_billing_line_items_billing_date",
            "billing_line_items",
            ["billing_date"],
        )
        op.create_index(
            "ix_billing_line_items_owner_principal_id",
            "billing_line_items",
            ["owner_principal_id"],
        )
        op.create_index(
            "ix_billing_line_items_user_id", "billing_line_items", ["user_id"]
        )
        op.create_index(
            "ix_billing_line_items_invoice_id", "billing_line_items", ["invoice_id"]
        )

    if not table_exists("billing_invoices"):
        op.create_table(
            "billing_invoices",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("owner_principal_id", sa.Integer(), nullable=False),
            sa.Column("billing_period", sa.String(length=7), nullable=False),
            sa.Column(
                "status",
                sa.String(length=16),
                nullable=False,
                server_default="draft",
            ),
            sa.Column(
                "currency",
                sa.String(length=8),
                nullable=False,
                server_default="USD",
            ),
            sa.Column("total_amount", sa.Numeric(20, 8), nullable=False),
            sa.Column(
                "line_item_count", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column("breakdown", JSON(), nullable=False),
            sa.Column("issued_at", UTCDateTime(), nullable=True),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
            sa.UniqueConstraint(
                "owner_principal_id",
                "billing_period",
                name="uq_billing_invoices_org_period",
            ),
        )
        op.create_index(
            "ix_billing_invoices_owner_principal_id",
            "billing_invoices",
            ["owner_principal_id"],
        )
        op.create_index(
            "ix_billing_invoices_billing_period",
            "billing_invoices",
            ["billing_period"],
        )

    if not table_exists("billing_budgets"):
        op.create_table(
            "billing_budgets",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("owner_principal_id", sa.Integer(), nullable=False),
            sa.Column("cost_center_id", sa.Integer(), nullable=True),
            sa.Column("name", sa.String(length=128), nullable=False),
            sa.Column("monthly_limit", sa.Numeric(20, 8), nullable=False),
            sa.Column(
                "currency",
                sa.String(length=8),
                nullable=False,
                server_default="USD",
            ),
            sa.Column(
                "warn_threshold_pct",
                sa.Integer(),
                nullable=False,
                server_default="80",
            ),
            sa.Column(
                "critical_threshold_pct",
                sa.Integer(),
                nullable=False,
                server_default="95",
            ),
            sa.Column(
                "last_alert_pct", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column("last_alert_period", sa.String(length=7), nullable=True),
            sa.Column(
                "enabled", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
        )
        op.create_index(
            "ix_billing_budgets_owner_principal_id",
            "billing_budgets",
            ["owner_principal_id"],
        )


def downgrade() -> None:
    for table_name in (
        "billing_budgets",
        "billing_invoices",
        "billing_line_items",
        "pricing_rates",
        "cost_centers",
    ):
        if table_exists(table_name):
            op.drop_table(table_name)
