"""Forward reconcile autoscaling, sleeping-instance and resource-pool schema.

The upstream bundle b6e37a509d24 gained these fields after some installations
already applied it. A later revision must explicitly add them to those
databases without replaying the historical bundle or imputing old data.

Revision ID: e73a9f6c0b21
Revises: f4c3b7e20d19
"""
from importlib import import_module

from alembic import op
import sqlalchemy as sa

revision = "e73a9f6c0b21"
down_revision = "f4c3b7e20d19"
branch_labels = None
depends_on = None

_FIELDS = {
    "models": {"autoscaling_policy", "scaling_status", "resource_pool_id"},
    "model_instances": {"boot_id", "sleep_status"},
}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not all(inspector.has_table(table) for table in _FIELDS):
        raise RuntimeError("Missing required model/instance tables")
    if not any(c["name"] == "state" for c in inspector.get_columns("model_instances")):
        raise RuntimeError("Missing required model_instances.state column")

    bundle = import_module(
        "gpustack.migrations.versions."
        "2026_11_26_1000-b6e37a509d24_v2_4_0_database_changes"
    )
    bundle._upgrade_autoscaling_columns()
    bundle._upgrade_instance_sleep()
    bundle._upgrade_resource_pool_columns()

    inspector = sa.inspect(bind)
    for table, expected in _FIELDS.items():
        if not expected <= {c["name"] for c in inspector.get_columns(table)}:
            raise RuntimeError(f"Required autoscaling/sleep schema missing from {table}")
    if bind.dialect.name == "postgresql":
        if "SLEEPING" not in bundle._postgres_instance_states(bind):
            raise RuntimeError("SLEEPING missing from active instance-state enum")
    elif bind.dialect.name == "mysql":
        state_type = next(
            c["type"] for c in inspector.get_columns("model_instances")
            if c["name"] == "state"
        )
        enum_values = getattr(state_type, "enums", None)
        if enum_values is not None and "SLEEPING" not in enum_values:
            raise RuntimeError("SLEEPING missing from model_instances native enum")


def downgrade() -> None:
    # An older worker may not decode SLEEPING or respect autoscaling and pool
    # ownership. Retain original evidence and use a verified rollback snapshot.
    raise RuntimeError("Autoscaling/sleep schema rollback requires a verified snapshot")
