from importlib import import_module

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
import sqlalchemy as sa

BUNDLE = import_module(
    'tokenflash.migrations.versions.'
    '2026_11_26_1000-b6e37a509d24_v2_4_0_database_changes'
)
REPAIR = import_module(
    'tokenflash.migrations.versions.'
    '2026_12_14_1400-e4bb013a720b_reconcile_dashboard_usage'
)
DETAIL_TABLES = ('model_usage_details', 'model_usage_details_archive')


@pytest.mark.parametrize('bundle_already_complete', [False, True])
def test_upgrade_dashboard_usage_from_both_bundle_shapes(
    monkeypatch, bundle_already_complete
):
    engine = sa.create_engine('sqlite://')
    with engine.begin() as conn:
        for name in ('model_usages', *DETAIL_TABLES):
            cluster = ', cluster_id INTEGER' if name in DETAIL_TABLES else ''
            count = ', request_count INTEGER NOT NULL' if name == 'model_usages' else ''
            conn.execute(
                sa.text(
                    f'CREATE TABLE {name} (id INTEGER PRIMARY KEY, date TEXT, '
                    f'model_id INTEGER, consumer_principal_id INTEGER{cluster}{count})'
                )
            )
        conn.execute(sa.text("INSERT INTO model_usages VALUES (1,'2026-12-13',11,5,1)"))
        conn.execute(
            sa.text("INSERT INTO model_usage_details VALUES (1,'2026-12-13',11,5,7)")
        )
        calls = []
        migrate = BUNDLE._upgrade_dashboard_usage

        def record_reconciliation():
            calls.append(True)
            migrate()

        monkeypatch.setattr(BUNDLE, '_upgrade_dashboard_usage', record_reconciliation)
        assert REPAIR.down_revision == BUNDLE.revision
        with Operations.context(MigrationContext.configure(conn)):
            if bundle_already_complete:
                BUNDLE._upgrade_dashboard_usage()
                calls.clear()
            REPAIR.upgrade()
            assert len(calls) == (0 if bundle_already_complete else 1)
            REPAIR.upgrade()
            assert len(calls) == (0 if bundle_already_complete else 1)
            REPAIR.downgrade()

        for table in ('model_usages', *DETAIL_TABLES):
            inspector = sa.inspect(conn)
            assert any(
                index['name'] == f'ix_{table}_dashboard_scope_date'
                and index['column_names']
                == [
                    'consumer_principal_id',
                    'date',
                    'cluster_id',
                ]
                for index in inspector.get_indexes(table)
            )
            cols = {col['name'] for col in inspector.get_columns(table)}
            assert {'cluster_id', 'request_count'} <= cols
            if table in DETAIL_TABLES:
                assert {'consumer_name', 'consumer_principal_kind'} <= cols
        assert conn.execute(
            sa.text('SELECT id, cluster_id, request_count FROM model_usages')
        ).all() == [(1, 7, 1)]
        assert (
            conn.execute(
                sa.text('SELECT request_count FROM model_usage_details')
            ).scalar_one()
            == 1
        )
