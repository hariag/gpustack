"""Create quotas, rate limits, and alerts tables.

Revision ID: a1b2c3d4e504
Revises: a1b2c3d4e503
"""

from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import table_exists
from tokenflash.schemas.common import JSON, UTCDateTime

revision = "a1b2c3d4e504"
down_revision = "a1b2c3d4e503"
branch_labels = None
depends_on = None


def _create_quota_tables() -> None:
    if not table_exists("quota_policies"):
        op.create_table(
            "quota_policies",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("owner_principal_id", sa.Integer(), nullable=True),
            sa.Column("scope_type", sa.String(length=32), nullable=False),
            sa.Column("scope_id", sa.Integer(), nullable=False),
            sa.Column("resource_type", sa.String(length=32), nullable=False),
            sa.Column("period", sa.String(length=16), nullable=False),
            sa.Column(
                "model_route_id", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column("limit_value", sa.BigInteger(), nullable=False),
            sa.Column(
                "action", sa.String(length=16), nullable=False, server_default="block"
            ),
            sa.Column(
                "warn_threshold_pct",
                sa.Integer(),
                nullable=False,
                server_default="80",
            ),
            sa.Column(
                "critical_threshold_pct",
                sa.Integer(),
                nullable=False,
                server_default="95",
            ),
            sa.Column(
                "enabled", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column("description", sa.String(length=255), nullable=True),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
            sa.UniqueConstraint(
                "scope_type",
                "scope_id",
                "resource_type",
                "period",
                "model_route_id",
                name="uq_quota_policies_target",
            ),
        )
        op.create_index(
            "ix_quota_policies_owner_principal_id",
            "quota_policies",
            ["owner_principal_id"],
        )

    if not table_exists("quota_usage_counters"):
        op.create_table(
            "quota_usage_counters",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("policy_id", sa.Integer(), nullable=False),
            sa.Column("period_key", sa.String(length=32), nullable=False),
            sa.Column(
                "used_value", sa.BigInteger(), nullable=False, server_default="0"
            ),
            sa.Column(
                "reserved_value", sa.BigInteger(), nullable=False, server_default="0"
            ),
            sa.Column(
                "last_alert_pct", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
            sa.UniqueConstraint(
                "policy_id",
                "period_key",
                name="uq_quota_usage_counters_policy_period",
            ),
        )
        op.create_index(
            "ix_quota_usage_counters_policy_id",
            "quota_usage_counters",
            ["policy_id"],
        )

    if not table_exists("quota_reservations"):
        op.create_table(
            "quota_reservations",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("policy_id", sa.Integer(), nullable=False),
            sa.Column("period_key", sa.String(length=32), nullable=False),
            sa.Column("attempt_id", sa.String(length=128), nullable=False),
            sa.Column("reserved_value", sa.BigInteger(), nullable=False),
            sa.Column("actual_value", sa.BigInteger(), nullable=True),
            sa.Column(
                "status",
                sa.String(length=16),
                nullable=False,
                server_default="reserved",
            ),
            sa.Column("expires_at", UTCDateTime(), nullable=True),
            sa.Column("resource_ref", sa.String(length=128), nullable=True),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
            sa.UniqueConstraint(
                "policy_id",
                "attempt_id",
                name="uq_quota_reservations_policy_attempt",
            ),
        )
        op.create_index(
            "ix_quota_reservations_policy_id",
            "quota_reservations",
            ["policy_id"],
        )
        op.create_index(
            "ix_quota_reservations_expires_at",
            "quota_reservations",
            ["expires_at"],
        )


def _create_rate_limit_tables() -> None:
    if table_exists("rate_limit_policies"):
        return
    op.create_table(
        "rate_limit_policies",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("owner_principal_id", sa.Integer(), nullable=True),
        sa.Column("scope_type", sa.String(length=32), nullable=False),
        sa.Column("scope_id", sa.Integer(), nullable=False),
        sa.Column("model_route_id", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rpm", sa.Integer(), nullable=True),
        sa.Column("tpm", sa.Integer(), nullable=True),
        sa.Column("max_concurrent_requests", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("deleted_at", UTCDateTime(), nullable=True),
        sa.UniqueConstraint(
            "scope_type",
            "scope_id",
            "model_route_id",
            name="uq_rate_limit_policies_target",
        ),
    )
    op.create_index(
        "ix_rate_limit_policies_owner_principal_id",
        "rate_limit_policies",
        ["owner_principal_id"],
    )


def _create_alert_tables() -> None:
    if not table_exists("alert_channels"):
        op.create_table(
            "alert_channels",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("owner_principal_id", sa.Integer(), nullable=True),
            sa.Column("name", sa.String(length=128), nullable=False),
            sa.Column("channel_type", sa.String(length=32), nullable=False),
            sa.Column("config", JSON(), nullable=False),
            sa.Column("encrypted_secrets", sa.Text(), nullable=True),
            sa.Column(
                "enabled", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
        )
        op.create_index(
            "ix_alert_channels_owner_principal_id",
            "alert_channels",
            ["owner_principal_id"],
        )

    if not table_exists("alert_rules"):
        op.create_table(
            "alert_rules",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("owner_principal_id", sa.Integer(), nullable=True),
            sa.Column("name", sa.String(length=128), nullable=False),
            sa.Column("rule_type", sa.String(length=48), nullable=False),
            sa.Column(
                "severity",
                sa.String(length=16),
                nullable=False,
                server_default="warning",
            ),
            sa.Column("condition", JSON(), nullable=False),
            sa.Column("channel_ids", JSON(), nullable=False),
            sa.Column(
                "cooldown_minutes",
                sa.Integer(),
                nullable=False,
                server_default="15",
            ),
            sa.Column(
                "enabled", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column("created_by", sa.Integer(), nullable=True),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
        )
        op.create_index(
            "ix_alert_rules_owner_principal_id",
            "alert_rules",
            ["owner_principal_id"],
        )
        op.create_index(
            "ix_alert_rules_rule_type",
            "alert_rules",
            ["rule_type"],
        )

    if not table_exists("alert_events"):
        op.create_table(
            "alert_events",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("owner_principal_id", sa.Integer(), nullable=True),
            sa.Column("rule_id", sa.Integer(), nullable=True),
            sa.Column("dedup_key", sa.String(length=255), nullable=False),
            sa.Column("rule_type", sa.String(length=48), nullable=False),
            sa.Column("severity", sa.String(length=16), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("payload", JSON(), nullable=True),
            sa.Column(
                "status",
                sa.String(length=24),
                nullable=False,
                server_default="firing",
            ),
            sa.Column("fired_at", UTCDateTime(), nullable=False),
            sa.Column("resolved_at", UTCDateTime(), nullable=True),
            sa.Column("acknowledged_at", UTCDateTime(), nullable=True),
            sa.Column("acknowledged_by", sa.Integer(), nullable=True),
            sa.Column("delivery_status", sa.String(length=32), nullable=True),
            sa.Column(
                "delivery_attempts",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
        )
        op.create_index(
            "ix_alert_events_owner_principal_id",
            "alert_events",
            ["owner_principal_id"],
        )
        op.create_index(
            "ix_alert_events_rule_id",
            "alert_events",
            ["rule_id"],
        )
        op.create_index(
            "ix_alert_events_dedup_key",
            "alert_events",
            ["dedup_key"],
        )
        op.create_index(
            "ix_alert_events_status",
            "alert_events",
            ["status"],
        )


def upgrade() -> None:
    _create_quota_tables()
    _create_rate_limit_tables()
    _create_alert_tables()


def downgrade() -> None:
    for table_name in (
        "alert_events",
        "alert_rules",
        "alert_channels",
        "rate_limit_policies",
        "quota_reservations",
        "quota_usage_counters",
        "quota_policies",
    ):
        if table_exists(table_name):
            op.drop_table(table_name)
