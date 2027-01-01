"""Ensure dashboard usage fields exist on databases already stamped at the bundle.

Revision ID: e4bb013a720b
Revises: b6e37a509d24
"""

from importlib import import_module

from tokenflash.migrations.utils import column_exists, index_exists, table_exists

revision = 'e4bb013a720b'
down_revision = 'b6e37a509d24'
branch_labels = None
depends_on = None

_REQUIRED_COLUMNS = {
    'model_usages': ('cluster_id',),
    'model_usage_details': (
        'consumer_name', 'consumer_principal_kind', 'request_count',
    ),
    'model_usage_details_archive': (
        'consumer_name', 'consumer_principal_kind', 'request_count',
    ),
}


def upgrade() -> None:
    # When the complete schema is already present the bundle has already
    # handled this data; do not scan the usage tables a second time.
    for table, columns in _REQUIRED_COLUMNS.items():
        if table_exists(table) and (
            any(not column_exists(table, column) for column in columns)
            or not index_exists(table, f'ix_{table}_dashboard_scope_date')
        ):
            bundle = import_module(
                'tokenflash.migrations.versions.'
                '2026_11_26_1000-b6e37a509d24_v2_4_0_database_changes'
            )
            bundle._upgrade_dashboard_usage()
            return


def downgrade() -> None:
    # The parent bundle in this build expects the dashboard fields. Keep the
    # additive schema and historical usage when stepping back to that revision.
    pass
