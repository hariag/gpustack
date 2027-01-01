"""Private native inventory generation and replay fence.

Revision ID: 9299d1f807ab
Revises: ad0c2852d173
"""
from alembic import op
import sqlalchemy as sa

from gpustack.migrations.utils import table_exists

revision = "9299d1f807ab"
down_revision = "ad0c2852d173"
branch_labels = None
depends_on = None


_TABLE = "worker_native_inventory_generations"


def _require_empty_inventory_table() -> None:
    # MySQL can commit the DDL before Alembic records the revision. Only
    # resume from the known, empty layout, never from ambiguous live state.
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = inspector.get_columns(_TABLE)
    expected = {
        "worker_id": ("INTEGER", False),
        "generation": ("VARCHAR(36)", False),
        "capability_digest": ("VARCHAR(64)", False),
        "sequence": ("BIGINT", False),
        "process_incarnation": ("VARCHAR(36)", True),
    }
    actual = {col["name"]: (str(col["type"]), col["nullable"]) for col in columns}
    pk = inspector.get_pk_constraint(_TABLE)
    fks = inspector.get_foreign_keys(_TABLE)
    if (
        actual != expected
        or any(
            c.get("default") is not None
            or c.get("computed")
            or c.get("identity")
            or c.get("autoincrement") is True
            or getattr(c["type"], "unsigned", False)
            for c in columns
        )
        or pk["constrained_columns"] != ["worker_id"]
        or inspector.get_unique_constraints(_TABLE)
        or any(index["unique"] for index in inspector.get_indexes(_TABLE))
        or len(fks) != 1
        or fks[0]["constrained_columns"] != ["worker_id"]
        or fks[0]["referred_table"] != "workers"
        or fks[0]["referred_columns"] != ["id"]
        or fks[0].get("referred_schema") not in (None, inspector.default_schema_name)
        or fks[0].get("options", {}).get("ondelete") != "CASCADE"
    ):
        raise RuntimeError(f"Unexpected schema for {_TABLE}; manual review required")
    probe = sa.select(sa.literal(1)).select_from(sa.table(_TABLE)).limit(1)
    if conn.execute(probe).first():
        raise RuntimeError(f"Refusing to adopt or drop populated {_TABLE}")


def upgrade() -> None:
    if not op.get_context().as_sql and table_exists(_TABLE):
        _require_empty_inventory_table()
        return
    op.create_table(
        _TABLE,
        sa.Column(
            "worker_id",
            sa.Integer(),
            sa.ForeignKey("workers.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("generation", sa.String(36), nullable=False),
        sa.Column("capability_digest", sa.String(64), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("process_incarnation", sa.String(36), nullable=True),
    )


def downgrade() -> None:
    # Quiesce all writers before a downgrade. A prior DROP may already
    # have committed, while its Alembic version update did not.
    if not op.get_context().as_sql:
        if not table_exists(_TABLE):
            return
        _require_empty_inventory_table()
    op.drop_table(_TABLE)
