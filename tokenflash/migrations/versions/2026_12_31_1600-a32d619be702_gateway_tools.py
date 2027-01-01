"""Versioned grants and the invocation ledger for existing TokenFlash installations."""
from alembic import op
import sqlalchemy as sa

from tokenflash.migrations.utils import table_exists

revision = "a32d619be702"
down_revision = "b1d0e634a7c2"
branch_labels = None
depends_on = None


metadata = sa.MetaData()


def identifier(name="id"):
    return sa.Column(name, sa.String(64), primary_key=True)


def owner():
    return sa.Column("scope_id", sa.Integer, nullable=False)


def actor():
    return sa.Column("actor_id", sa.Integer, nullable=False)


def timestamp():
    return sa.Column("created_at", sa.DateTime, nullable=False)


tools = sa.Table(
    "tf_gateway_tools", metadata, owner(), sa.Column("slug", sa.String(64), nullable=False),
    sa.Column("revision", sa.Integer, nullable=False),
    sa.Column("enabled", sa.Boolean, nullable=False),
    sa.Column("allow_external", sa.Boolean, nullable=False),
    sa.Column("user_ids", sa.JSON, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False),
    sa.PrimaryKeyConstraint("scope_id", "slug"),
)
clients = sa.Table(
    "tf_gateway_clients", metadata, identifier(), owner(), actor(), timestamp(),
    sa.Column("label", sa.String(128), nullable=False),
    sa.Column("digest", sa.String(64), nullable=False),
    sa.Column("revisions", sa.JSON, nullable=False),
    sa.Column("revoked", sa.Boolean, nullable=False),
    sa.Column("expires_at", sa.DateTime, nullable=False),
    sa.Index("ix_tf_client_scope", "scope_id", "actor_id"),
)
events = sa.Table(
    "tf_gateway_events", metadata, identifier(), owner(), actor(), timestamp(),
    sa.Column("client_id", sa.String(64), nullable=False),
    sa.Column("source", sa.String(24), nullable=False),
    sa.Column("slug", sa.String(64), nullable=False),
    sa.Column("revision", sa.Integer, nullable=False),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("reason", sa.String(64), nullable=False),
    sa.Column("duration_ms", sa.Integer, nullable=False),
    sa.Index("ix_tf_event_scope", "scope_id", "actor_id", "created_at"),
)
policies = sa.Table(
    "tf_gateway_policy_versions", metadata,
    sa.Column("revision", sa.Integer, primary_key=True, autoincrement=False),
    actor(), timestamp(),
    sa.Column("changed", sa.String(64), nullable=False),
    sa.Column("rules", sa.JSON, nullable=False),
)


def upgrade():
    for table in metadata.sorted_tables:
        if not table_exists(table.name):
            table.create(op.get_bind())


def downgrade():
    for table in reversed(metadata.sorted_tables):
        if table_exists(table.name):
            table.drop(op.get_bind())
