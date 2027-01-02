"""Store exchange rate revisions and posting-time display values without repricing history.

Revision ID: 20270102ef01
Revises: ec7b156d92af
"""

from datetime import datetime, timezone
from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import column_exists, table_exists
from tokenflash.schemas.common import JSON, UTCDateTime

revision = "20270102ef01"
down_revision = "ec7b156d92af"
branch_labels = None
depends_on = None

_RATES = "billing_exchange_rates"
_LINES = "billing_line_items"
_INVOICES = "billing_invoices"


def _currency_defaults(previous, target):
    # Only change the default for new records. Do not touch an operator's
    # custom default, contractual amounts or pre-existing currency columns.
    inspector = sa.inspect(op.get_bind())
    for name in ("pricing_rates", "billing_budgets", _LINES, _INVOICES):
        if not table_exists(name):
            continue
        info = next(
            (col for col in inspector.get_columns(name) if col["name"] == "currency"),
            None,
        )
        if not info:
            continue
        value = str(info.get("default") or "").split("::", 1)[0].strip("() '")
        if value == previous:
            with op.batch_alter_table(name) as batch:
                batch.alter_column(
                    "currency",
                    existing_type=info["type"],
                    existing_nullable=info["nullable"],
                    server_default=target,
                )


def upgrade():
    conn = op.get_bind()
    if not table_exists(_RATES):
        op.create_table(
            _RATES,
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
            sa.Column("effective_at", UTCDateTime(), nullable=False),
            sa.Column("rates", JSON(), nullable=False),
            sa.Column("published_by", sa.Integer, nullable=True),
            sa.Column("note", sa.String(160), nullable=False),
        )
    rates = sa.table(
        _RATES,
        sa.column("id", sa.Integer),
        sa.column("effective_at", UTCDateTime()),
        sa.column("rates", JSON()),
        sa.column("note", sa.String(160)),
    )
    if conn.execute(sa.select(rates.c.id).where(rates.c.id == 1)).first() is None:
        conn.execute(
            rates.insert().values(
                id=1,
                effective_at=datetime(2026, 12, 31, 15, tzinfo=timezone.utc),
                rates={
                    "CNY": "1",
                    "USD": "6.666509211148",
                    "JPY": "0.040999941898",
                    "KRW": "0.005018633629",
                    "EUR": "7.0565",
                },
                note="ECB 2026-12-31",
            )
        )
    _currency_defaults("USD", "CNY")
    for table in (_LINES, _INVOICES):
        if not column_exists(table, "fx_snapshot"):
            op.add_column(table, sa.Column("fx_snapshot", JSON(), nullable=True))
    if not column_exists(_LINES, "fx_version"):
        op.add_column(_LINES, sa.Column("fx_version", sa.Integer, nullable=True))


def downgrade():
    conn = op.get_bind()
    for table, field in (
        (_RATES, "id"),
        (_LINES, "fx_version"),
        (_INVOICES, "fx_snapshot"),
    ):
        if table_exists(table) and column_exists(table, field):
            data = sa.table(table, sa.column(field))
            cond = data.c[field] > 1 if table == _RATES else data.c[field].is_not(None)
            if conn.execute(
                sa.select(sa.literal(1)).select_from(data).where(cond).limit(1)
            ).first():
                raise RuntimeError(
                    "Downgrade would destroy published rates or settlement snapshots. Restore the pre-upgrade backup instead."
                )
    _currency_defaults("CNY", "USD")
    if column_exists(_LINES, "fx_version"):
        op.drop_column(_LINES, "fx_version")
    for table in (_INVOICES, _LINES):
        if column_exists(table, "fx_snapshot"):
            op.drop_column(table, "fx_snapshot")
    if table_exists(_RATES):
        op.drop_table(_RATES)
