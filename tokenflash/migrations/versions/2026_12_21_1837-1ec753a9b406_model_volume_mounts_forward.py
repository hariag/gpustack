"""Reconcile nullable model volume mounts for existing deployments.

The existing JSON column may already hold mount definitions on installations
from a different compatible history. Leave those definitions intact.
"""

import sqlalchemy as sa
from alembic import op

revision = "1ec753a9b406"
down_revision = "f7915ed4d2a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("models"):
        raise RuntimeError("required models table is missing")
    present = next(
        (column for column in inspector.get_columns("models") if column["name"] == "volume_mounts"),
        None,
    )
    if present is None:
        op.add_column(
            "models", sa.Column("volume_mounts", sa.JSON(none_as_null=True), nullable=True)
        )
        return

    if (
        not isinstance(present["type"], sa.JSON)
        or present["nullable"] is not True
        or present.get("default") is not None
    ):
        raise RuntimeError(
            "models.volume_mounts must be nullable JSON with no default; "
            "reconcile the existing column before upgrading"
        )


def downgrade() -> None:
    # Older code ignores this column; removing it would erase mount definitions
    # and could drop a column this migration never created.
    pass
