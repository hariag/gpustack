"""Add the deployment-recipe schema to databases already past b6e37a509d24.

The recipe DDL was added to a revision already used by this fork's old
databases. An upgrade of such a database does not re-run that revision.
Fresh databases may already have the schema, so each addition is guarded.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql
from sqlmodel.sql.sqltypes import AutoString

from tokenflash.migrations.utils import column_exists, table_exists
from tokenflash.schemas.common import UTCDateTime

revision = "ea10c824d712"
down_revision = "d3a42ec7b6f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not table_exists("custom_recipes"):
        op.create_table(
            "custom_recipes",
            sa.Column("created_at", UTCDateTime(), nullable=False),
            sa.Column("updated_at", UTCDateTime(), nullable=False),
            sa.Column("deleted_at", UTCDateTime(), nullable=True),
            sa.Column("name", AutoString(), nullable=False),
            sa.Column("scope_key", sa.String(64), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("recipe", sa.JSON(), nullable=False),
            sa.Column("owner_principal_id", sa.Integer(), nullable=True),
            sa.Column("id", sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(
                ["owner_principal_id"], ["principals.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("scope_key", name="uix_custom_recipes_name_per_owner"),
        )

    if table_exists("catalog_sources"):
        columns = (
            sa.Column(
                "recipe_content",
                sa.Text().with_variant(mysql.LONGTEXT(), "mysql"),
                nullable=True,
            ),
            sa.Column("recipe_content_hash", AutoString(), nullable=True),
            sa.Column("recipe_remote_hash", AutoString(), nullable=True),
        )
        for column in columns:
            if not column_exists("catalog_sources", column.name):
                op.add_column("catalog_sources", column)

    if table_exists("catalog_model_entries") and not column_exists(
        "catalog_model_entries", "payload_hash"
    ):
        op.add_column(
            "catalog_model_entries",
            sa.Column("payload_hash", AutoString(), nullable=True),
        )


def downgrade() -> None:
    # These objects can predate this repair, and dropping them here would
    # remove custom recipes or publication metadata. Rolling back this
    # revision only changes the ledger, not the recipe data.
    pass
