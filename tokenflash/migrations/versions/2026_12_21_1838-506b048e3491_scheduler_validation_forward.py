"""Reconcile nullable deployment validation state without rewriting history."""

import sqlalchemy as sa
from alembic import op

revision = "506b048e3491"
down_revision = "1ec753a9b406"
branch_labels = None
depends_on = None

_FIELDS = (
    ("models", "scheduler_validation", sa.String(6)),
    ("model_instances", "scheduler_validation_result", sa.JSON(none_as_null=True)),
)


def _compatible(column: dict, expected: sa.types.TypeEngine) -> bool:
    actual = column["type"]
    if isinstance(expected, sa.JSON):
        correct_type = isinstance(actual, sa.JSON)
    else:
        correct_type = isinstance(actual, sa.VARCHAR) and actual.length == expected.length
    return (
        correct_type
        and column["nullable"] is True
        and column.get("default") is None
    )


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    additions = []
    # Validate both tables and columns before issuing DDL on backends without
    # transactional schema changes.
    for table, name, expected in _FIELDS:
        if not inspector.has_table(table):
            raise RuntimeError(f"required {table} table is missing")
        found = next(
            (column for column in inspector.get_columns(table) if column["name"] == name),
            None,
        )
        if found is None:
            additions.append((table, name, expected))
        elif not _compatible(found, expected):
            raise RuntimeError(
                f"{table}.{name} has an incompatible type, nullability, or default; "
                "reconcile the existing column before upgrading"
            )
    for table, name, expected in additions:
        op.add_column(table, sa.Column(name, expected, nullable=True))


def downgrade() -> None:
    # Keep persisted state, including columns already present before upgrade.
    pass
