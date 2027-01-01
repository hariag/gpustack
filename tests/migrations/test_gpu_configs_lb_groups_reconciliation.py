from importlib import import_module

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

REPAIR = import_module(
    'tokenflash.migrations.versions.'
    '2026_12_14_1836-ad0c2852d173_reconcile_gpu_configs_and_lb_groups'
)
COLUMNS = {'workers': 'gpu_device_configs', 'model_route_targets': 'groups'}


@pytest.mark.parametrize('original_columns', [(), ('workers',), tuple(COLUMNS)])
def test_reconcile_existing_database_without_discarding_configuration(
    original_columns,
):
    script = ScriptDirectory('tokenflash/migrations')
    # In particular, databases stamped on the previous fork head must receive
    # exactly this revision without replaying the bundled b6 upgrade.
    pending = list(script.iterate_revisions(REPAIR.revision, 'e4bb013a720b'))
    assert [step.revision for step in pending] == [REPAIR.revision]

    engine = sa.create_engine('sqlite://')
    with engine.begin() as conn:
        for table, name in COLUMNS.items():
            cols = [sa.Column('id', sa.Integer(), primary_key=True)]
            if table in original_columns:
                cols.append(sa.Column(name, sa.JSON()))
            schema = sa.Table(table, sa.MetaData(), *cols)
            schema.create(conn)
            values = {'id': 1}
            if table in original_columns:
                values[name] = _config(table)
            conn.execute(schema.insert().values(**values))

        with Operations.context(MigrationContext.configure(conn)):
            REPAIR.upgrade()
            REPAIR.upgrade()
            REPAIR.downgrade()

        for table, name in COLUMNS.items():
            schema = sa.Table(table, sa.MetaData(), autoload_with=conn)
            assert isinstance(schema.c[name].type, sa.JSON)
            assert schema.c[name].nullable
            expected = _config(table) if table in original_columns else None
            assert conn.execute(sa.select(schema)).one() == (1, expected)


def _config(table):
    if table == 'workers':
        return {'GPU-01': {'labels': {'pool': 'decode'}, 'maintenance': True}}
    return ['primary']
