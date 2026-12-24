"""Merge the native inventory generation and upstream migration histories.

Revision ID: 43bb54fc0a12
Revises: 9299d1f807ab, a8269a50f211
"""
revision = "43bb54fc0a12"
down_revision = ("9299d1f807ab", "a8269a50f211")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    """Graph-only merge: there is no schema change to reverse here.

    Alembic restores the parent revision markers; each parent owns its DDL.
    """
    pass
