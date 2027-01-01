"""Apply request-priority schema without rewriting applied b6e37.

Candidate; sources pinned to upstream d5eee749. Never guess which value
wins on databases with interim numeric priority fields or grants. Those
layouts must be audited and migrated separately before retrying.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import sqlmodel
import tokenflash
from tokenflash.migrations.utils import column_exists, index_exists, table_exists

revision = "f7915ed4d2a6"
down_revision = "ea10c824d712"
branch_labels = None
depends_on = None
_REQUEST_PRIORITY_CLASS_COLUMN_TABLES = ("principals", "api_keys")
_REQUEST_PRIORITY_POLICY_DEFAULT = "DECREASE_ONLY"
_REQUEST_PRIORITY_MODE_VALUES = ("OFF", "AUTO", "INCREASE", "DECREASE")


def upgrade() -> None:
    if not all(table_exists(t) for t in ("principals", "api_keys", "models")):
        raise RuntimeError("required pre-priority schema is incomplete")
    if table_exists("api_key_request_priorities") or any(
        column_exists(t, "request_priority") for t in ("principals", "api_keys")
    ):
        raise RuntimeError("interim priority grants require an explicit reconciliation")
    had_user_class = column_exists("principals", "request_priority_class_id")
    _upgrade_request_priority_classes_on_callers()
    _upgrade_request_priority_mode()
    _create_request_priority_classes()
    if not had_user_class:
        _settle_request_priority_users()


def downgrade() -> None:
    raise RuntimeError("priority data is not automatically reversible; restore a verified snapshot")


def _upgrade_request_priority_classes_on_callers() -> None:
    """The class a user is granted and a key may name, beside the number."""
    for table in _REQUEST_PRIORITY_CLASS_COLUMN_TABLES:
        if table_exists(table) and not column_exists(
            table, 'request_priority_class_id'
        ):
            op.add_column(
                table,
                sa.Column('request_priority_class_id', sa.Integer(), nullable=True),
            )
    table = 'principals'
    if table_exists(table) and not column_exists(table, 'request_priority_policy'):
        # NOT NULL with a default: on each of the four databases, adding a
        # column with a default fills the existing rows with it.
        op.add_column(
            table,
            sa.Column(
                'request_priority_policy',
                sa.String(32),
                nullable=False,
                server_default=_REQUEST_PRIORITY_POLICY_DEFAULT,
            ),
        )


def _upgrade_request_priority_mode() -> None:
    if not table_exists('models') or column_exists('models', 'request_priority_mode'):
        return
    mode = _request_priority_mode_enum()
    bind = op.get_bind()
    if bind.dialect.name in ('postgresql', 'mysql'):
        mode.create(bind, checkfirst=True)
    column_type = mode
    if bind.dialect.name == 'postgresql':
        # The type exists by now. The reference tells the batch operation not
        # to emit a second CREATE TYPE with the column, which would fail on
        # the type the line above just made. MySQL and OceanBase inline the
        # enum per column and have no separate type to collide with.
        column_type = postgresql.ENUM(
            *_REQUEST_PRIORITY_MODE_VALUES,
            name='requestprioritymodeenum',
            create_type=False,
        )
    with op.batch_alter_table('models', schema=None) as batch_op:
        # NOT NULL, the default filling the rows that already exist: each
        # keeps the gateway away from its requests' priority, as before.
        batch_op.add_column(
            sa.Column(
                'request_priority_mode',
                column_type,
                nullable=False,
                server_default='OFF',
            )
        )


def _request_priority_mode_enum() -> sa.Enum:
    return sa.Enum(*_REQUEST_PRIORITY_MODE_VALUES, name='requestprioritymodeenum')


def _create_request_priority_classes() -> None:
    """The request priority classes. The built-in rows are seeded by the
    server at startup rather than here, so a database created by
    ``create_all`` and one upgraded to this revision hold the same rows."""
    table = 'request_priority_classes'
    preexisting = table_exists(table)
    if preexisting:
        # Folded in after the table first shipped in this release: the
        # default, on a database that already holds the table.
        if not column_exists(table, 'is_default'):
            op.add_column(
                table,
                sa.Column(
                    'is_default', sa.Boolean(), server_default=sa.false(), nullable=False
                ),
            )
        _create_request_priority_class_indexes(table, preexisting)
        return
    op.create_table(
        table,
        sa.Column('created_at', tokenflash.schemas.common.UTCDateTime(), nullable=False),
        sa.Column('updated_at', tokenflash.schemas.common.UTCDateTime(), nullable=False),
        sa.Column('deleted_at', tokenflash.schemas.common.UTCDateTime(), nullable=True),
        sa.Column('name', sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column('value', sa.Integer(), nullable=False),
        sa.Column('description', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('builtin', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('is_default', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('id', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    _create_request_priority_class_indexes(table, preexisting)


def _settle_request_priority_users() -> None:
    """Name the default class for the users this revision introduces it to.

    A database upgraded from before the feature holds existing users and no
    class to name, and the server seeds the built-in classes at startup --
    after this revision, so it cannot be the one to settle them without a
    marker that says an administrator has since cleared them on purpose.
    Alembic runs this revision exactly once per database, so the settle lives
    here and needs no column to record it: it points the classless users at
    an inserted anchor row, which the startup seed then finds already there
    and leaves. A user an administrator clears after the upgrade stays
    cleared, because no later start repeats this.

    The anchor is whatever already fills the baseline slot: a database an
    earlier build of this release seeded carries the row under its earlier
    name ``normal`` (value 0), which the startup sync renames in place -- so
    this settles onto that row rather than inserting a second value-0 the
    unique index would reject. Only a database that carries no value-0 row at
    all gets the insert. The update names a single id in a subquery on a
    different table, so all four databases accept it.
    """
    classes = 'request_priority_classes'
    if not table_exists(classes) or not table_exists('principals'):
        return
    if not column_exists('principals', 'request_priority_class_id'):
        return
    if column_exists('principals', 'request_priority'):
        # A database an earlier build of this release left the number on: the
        # startup conversion names each user's class from that number, and it
        # is the conversion -- not this blanket settle -- that must place the
        # default. Stepping in here would give a legacy 40 the baseline.
        return
    bind = op.get_bind()
    anchor = bind.execute(
        sa.text(
            "SELECT id FROM request_priority_classes "
            "WHERE name = 'baseline' OR value = 0"
        )
    ).first()
    if anchor is None:
        bind.execute(
            sa.text(
                "INSERT INTO request_priority_classes "
                "(created_at, updated_at, name, value, builtin, is_default) "
                "VALUES (CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'baseline', 0, "
                "true, true)"
            )
        )
        anchor = bind.execute(
            sa.text(
                "SELECT id FROM request_priority_classes WHERE name = 'baseline'"
            )
        ).first()
    bind.execute(
        sa.text(
            "UPDATE principals SET request_priority_class_id = :anchor "
            "WHERE kind = 'USER' AND request_priority_class_id IS NULL"
        ),
        {"anchor": anchor[0]},
    )


def _create_request_priority_class_indexes(table: str, preexisting: bool) -> None:
    # A name and a value each belong to one class: both are looked up. A
    # table from an earlier build of this release may have come without
    # them, so the lookup is asked, not assumed.
    for index, column in (
        ('ix_request_priority_classes_name', 'name'),
        ('ix_request_priority_classes_value', 'value'),
    ):
        if not preexisting or not index_exists(table, index):
            _create_router_index(table, index, [column], unique=True)


def _create_router_index(table, name, columns, unique):
    with op.batch_alter_table(table, schema=None) as batch_op:
        batch_op.create_index(batch_op.f(name), columns, unique=unique)
