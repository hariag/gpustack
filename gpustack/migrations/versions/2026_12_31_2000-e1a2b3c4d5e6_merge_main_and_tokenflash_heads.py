"""Merge main (a5c9d0e3b7f1) and tokenflash (a32d619be702) Alembic heads.

Revision ID: e1a2b3c4d5e6
Revises: a5c9d0e3b7f1, a32d619be702
"""

revision = "e1a2b3c4d5e6"
down_revision = ("a5c9d0e3b7f1", "a32d619be702")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    # Merge-only revision joins two independent heads with no schema changes.
    pass
