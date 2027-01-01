"""Widen both system credential fields before the offline namespace change.

Revision ID: ec7b156d92af
Revises: d94a68ec40bf
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import column_exists, table_exists

revision = "ec7b156d92af"
down_revision = "d94a68ec40bf"
branch_labels = None
depends_on = None

_FIELDS = (("clusters", "registration_token"), ("workers", "token"))
_OLD_SIZE = 58
_NEW_SIZE = 128


def _resize(upgrading):
    conn = op.get_bind()
    pending = []
    for table, column in _FIELDS:
        if not table_exists(table) or not column_exists(table, column):
            continue
        details = next(
            c for c in sa.inspect(conn).get_columns(table) if c["name"] == column
        )
        length = getattr(details["type"], "length", None)
        if length is None:
            continue
        if upgrading:
            if length >= _NEW_SIZE:
                continue
        else:
            if length != _NEW_SIZE:
                continue
            # Preflight both tables before DDL, including on engines that
            # implicitly commit ALTER TABLE. Never truncate an active token.
            relation = sa.table(table, sa.column(column, sa.String()))
            largest = conn.scalar(
                sa.select(sa.func.max(sa.func.char_length(relation.c[column])))
            )
            if largest and largest > _OLD_SIZE:
                raise RuntimeError(
                    "Restore the previous system credentials before shrinking "
                    "the registration fields."
                )
        pending.append((table, column, details))

    for table, column, details in pending:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                column,
                existing_type=details["type"],
                existing_nullable=details["nullable"],
                existing_server_default=details["default"],
                type_=sa.String(_NEW_SIZE if upgrading else _OLD_SIZE),
            )


def upgrade():
    _resize(True)


def downgrade():
    _resize(False)
