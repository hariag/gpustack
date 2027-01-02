"""Upgrade a real pre-FX database twice. Earlier charges stay in their own currency only."""

from importlib import import_module

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from tokenflash.schemas.billing_fx import BillingExchangeRate
from tokenflash.server.billing_fx import INITIAL_RATES


def test_fx_migration_preserves_existing_money_and_seeds_offline_reference():
    module = import_module(
        "tokenflash.migrations.versions.2027_01_02_0430-20270102ef01_billing_fx"
    )
    assert module.down_revision == "ec7b156d92af"
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        for table in ("billing_line_items", "billing_invoices"):
            conn.exec_driver_sql(
                f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, currency TEXT NOT NULL DEFAULT 'USD', amount TEXT)"
            )
            conn.exec_driver_sql(f"INSERT INTO {table} VALUES(1,'JPY','120.01000000')")
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
            module.upgrade()
            rate = conn.execute(sa.select(BillingExchangeRate)).one()
            assert rate.id == 1 and rate.rates == INITIAL_RATES
            assert conn.exec_driver_sql(
                "SELECT currency, amount, fx_version, fx_snapshot FROM billing_line_items"
            ).one() == ("JPY", "120.01000000", None, None)
            assert conn.exec_driver_sql(
                "SELECT currency, amount, fx_snapshot FROM billing_invoices"
            ).one() == ("JPY", "120.01000000", None)
            conn.exec_driver_sql(
                "INSERT INTO billing_line_items (id,amount) VALUES(2,'0.03')"
            )
            assert (
                conn.exec_driver_sql(
                    "SELECT currency FROM billing_line_items WHERE id=2"
                ).scalar_one()
                == "CNY"
            )
            conn.exec_driver_sql(
                "UPDATE billing_line_items SET fx_version=1 WHERE id=2"
            )
            with pytest.raises(RuntimeError, match="settlement snapshots"):
                module.downgrade()
            conn.exec_driver_sql("DELETE FROM billing_line_items WHERE id=2")
            module.downgrade()
            assert "billing_exchange_rates" not in sa.inspect(conn).get_table_names()
            assert conn.exec_driver_sql("SELECT * FROM billing_line_items").one() == (
                1,
                "JPY",
                "120.01000000",
            )
    engine.dispose()
