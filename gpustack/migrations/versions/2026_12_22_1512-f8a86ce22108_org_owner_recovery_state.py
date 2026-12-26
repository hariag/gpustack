"""Store owner-recovery state and an append-only episode audit."""

import sqlalchemy as sa
from alembic import op

revision = "f8a86ce22108"
down_revision = "a8269a50f211"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "org_owner_recovery_audit",
        sa.Column("organization_id", sa.Integer(), primary_key=True),
        sa.Column("episode", sa.Integer(), primary_key=True),
        sa.Column("subject_user_id", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=False),
        sa.Column("cause", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("episode > 0"),
    )
    op.create_table(
        "org_owner_recovery_state",
        sa.Column("organization_id", sa.Integer(), primary_key=True),
        sa.Column("open_episode", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "open_episode"],
            [
                "org_owner_recovery_audit.organization_id",
                "org_owner_recovery_audit.episode",
            ],
            name="fk_org_owner_recovery_open_episode",
        ),
        sa.CheckConstraint("open_episode > 0"),
    )


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT COUNT(*) FROM org_owner_recovery_audit")).scalar():
        raise RuntimeError("Refusing to discard organization recovery audit")
    op.drop_table("org_owner_recovery_state")
    op.drop_table("org_owner_recovery_audit")
