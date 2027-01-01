"""Snapshot hourly rates, monthly plans, quota deductions and invoice currencies.

Revision ID: d94a68ec40bf
Revises: c7a96113b48d
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import table_exists, column_exists, index_exists
from tokenflash.schemas.common import JSON, UTCDateTime

revision = "d94a68ec40bf"
down_revision = "c7a96113b48d"
branch_labels = None
depends_on = None

OLD = "uq_billing_invoices_org_period"
NEW = "uq_billing_invoices_org_period_currency"
PLANS = "billing_plans"
LINES = "billing_line_items"
INVOICES = "billing_invoices"
RATE = "pricing_rates"


def _invoice_keys(previous, current, columns):
    inspector = sa.inspect(op.get_bind())
    names = {i["name"] for i in inspector.get_unique_constraints(INVOICES)}
    if current in names and previous not in names:
        return
    with op.batch_alter_table(INVOICES) as batch:
        if previous in names:
            batch.drop_constraint(previous, type_="unique")
        if current not in names:
            batch.create_unique_constraint(current, columns)


def _columns():
    return (
        (RATE, sa.Column("peak", JSON(), nullable=True)),
        (LINES, sa.Column("measured_at", UTCDateTime(), nullable=True)),
        (LINES, sa.Column("plan_id", sa.Integer(), nullable=True)),
        (LINES, sa.Column("plan_item", sa.Integer(), nullable=True)),
        (LINES, sa.Column("time_band", sa.String(16), nullable=False, server_default="standard")),
        (LINES, sa.Column("included_quantity", sa.Numeric(20,8), nullable=False, server_default="0")),
    )


def upgrade() -> None:
    if not table_exists(PLANS):
        op.create_table(
            PLANS,
            sa.Column("id",sa.Integer(),primary_key=True,autoincrement=True),
            sa.Column("owner_principal_id",sa.Integer(),nullable=False),
            sa.Column("name",sa.String(128),nullable=False),
            sa.Column("currency",sa.String(8),nullable=False),
            sa.Column("monthly_fee",sa.Numeric(20,8),nullable=False),
            sa.Column("first_month",sa.String(7),nullable=False),
            sa.Column("last_month",sa.String(7),nullable=True),
            sa.Column("items",JSON(),nullable=False),
            sa.Column("enabled",sa.Boolean(),nullable=False,server_default=sa.false()),
            sa.Column("created_by",sa.Integer(),nullable=True),
            sa.Column("created_at",UTCDateTime(),nullable=False),
            sa.Column("updated_at",UTCDateTime(),nullable=False),
            sa.Column("deleted_at",UTCDateTime(),nullable=True),
        )
    for table, column in _columns():
        if not column_exists(table, column.name):
            op.add_column(table, column)
    for table, col in [(PLANS,"owner_principal_id"), (LINES,"plan_id")]:
        name = f"ix_{table}_{col}"
        if not index_exists(table, name):
            op.create_index(name, table, [col])
    _invoice_keys(OLD, NEW, ["owner_principal_id", "billing_period", "currency"])


def downgrade() -> None:
    # Refuse lossy merges of different currencies. Keep the newer schema
    # until the corresponding financial records have been reconciled.
    duplicate = op.get_bind().execute(sa.text(
        "SELECT 1 FROM billing_invoices GROUP BY owner_principal_id, billing_period "
        "HAVING COUNT(*) > 1 LIMIT 1"
    )).first()
    if duplicate is not None:
        raise RuntimeError("Multiple currencies cannot share an invoice")
    _invoice_keys(NEW, OLD, ["owner_principal_id", "billing_period"])
    if index_exists(LINES,"ix_billing_line_items_plan_id"):
        op.drop_index("ix_billing_line_items_plan_id",table_name=LINES)
    for table, column in reversed(_columns()):
        if column_exists(table, column.name):
            op.drop_column(table, column.name)
    if table_exists(PLANS):
        op.drop_table(PLANS)
