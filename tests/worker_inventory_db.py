"""Install the private inventory table in narrow Worker database fixtures."""

from importlib import import_module

from alembic.migration import MigrationContext
from alembic.operations import Operations


def create_native_generation(connection):
    """The table is migration-owned and intentionally outside SQLModel metadata."""
    revision = import_module(
        "gpustack.migrations.versions."
        "2026_12_22_0920-9299d1f807ab_native_inventory_generation"
    )
    with Operations.context(MigrationContext.configure(connection)):
        revision.upgrade()
