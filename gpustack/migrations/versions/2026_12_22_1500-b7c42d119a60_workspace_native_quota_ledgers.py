"""Install empty private native-usage ledgers; no organization is enrolled."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b7c42d119a60"
down_revision: Union[str, None] = "f8a86ce22108"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = (
    "org_quota_counter",
    "org_quota_reservation",
    "org_quota_dispatch_binding",
    "org_quota_native_detail",
)
# The server-only model-instance adapter namespace lives in an existing column.
_BINDING_MARKER = "workspace_native_metering_v1"


def _principal_columns():
    return (
        sa.Column("org_id", sa.BigInteger(), primary_key=True),
        sa.Column("kind", sa.String(16), primary_key=True),
    )


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if existing.intersection(_TABLES):
        # Some review labs previously created ad hoc tables. Never treat
        # their untracked hard state as production-compatible or overwrite it.
        raise RuntimeError("Untracked workspace ledgers require audited migration")
    op.create_table(
        _TABLES[0],
        *_principal_columns(),
        sa.Column("period", sa.BigInteger(), nullable=False),
        sa.Column("limit_units", sa.BigInteger(), nullable=False),
        sa.Column("charged_units", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("period >= 0 AND limit_units >= 0 AND charged_units >= 0"),
    )
    op.create_table(
        _TABLES[1],
        *_principal_columns(),
        sa.Column("attempt_id", sa.String(64), primary_key=True),
        sa.Column("period", sa.BigInteger(), nullable=False),
        sa.Column("reserved_units", sa.BigInteger(), nullable=False),
        sa.Column("final_units", sa.BigInteger()),
        sa.CheckConstraint("reserved_units > 0 AND period >= 0"),
        sa.CheckConstraint("final_units >= 0 AND final_units <= reserved_units"),
    )
    op.create_table(
        _TABLES[2],
        *_principal_columns(),
        sa.Column("operation_id", sa.String(64), primary_key=True),
        sa.Column("dispatch_attempt_id", sa.String(32), nullable=False),
        sa.Column("binding_digest", sa.String(64), nullable=False),
        sa.Column("opened", sa.Boolean(), nullable=False),
        sa.Column(
            "cancelled_before_open",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("terminal_digest", sa.String(64)),
        sa.Column("terminal_input_units", sa.BigInteger()),
        sa.Column("terminal_output_units", sa.BigInteger()),
        sa.Column("terminal_cached_input_units", sa.BigInteger()),
        sa.Column("terminal_upstream_id", sa.String(255)),
        sa.Column("terminal_recorded_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "NOT (opened AND cancelled_before_open)",
            name="ck_workspace_open_or_cancelled",
        ),
        sa.CheckConstraint(
            "(terminal_digest IS NULL AND terminal_input_units IS NULL "
            "AND terminal_output_units IS NULL) OR "
            "(opened AND terminal_digest IS NOT NULL "
            "AND terminal_input_units IS NOT NULL AND terminal_input_units > 0 "
            "AND terminal_output_units IS NOT NULL AND terminal_output_units > 0)",
            name="ck_org_quota_full_terminal",
        ),
    )
    op.create_table(
        _TABLES[3],
        sa.Column("operation_id", sa.String(64), primary_key=True),
        sa.Column("org_id", sa.BigInteger(), nullable=False),
        sa.Column("dispatch_attempt_id", sa.String(32), nullable=False),
        sa.Column("terminal_digest", sa.String(64), nullable=False),
        sa.Column("detail_id", sa.BigInteger(), nullable=False, unique=True),
    )


def downgrade() -> None:
    db = op.get_bind()
    for name in _TABLES:
        if db.execute(
            sa.select(sa.literal(1)).select_from(sa.table(name)).limit(1)
        ).first():
            raise RuntimeError(
                "Cannot downgrade with configured or populated workspace ledgers"
            )
    instances = sa.table("model_instances", sa.column("adapter_state", sa.JSON()))
    with db.execute(
        sa.select(instances.c.adapter_state).where(
            instances.c.adapter_state.is_not(None)
        )
    ) as rows:
        for state in rows.scalars():
            if state is not None and (
                not isinstance(state, dict) or _BINDING_MARKER in state
            ):
                raise RuntimeError(
                    "Cannot downgrade with a protected or unknown launch"
                )
    for name in reversed(_TABLES):
        op.drop_table(name)
