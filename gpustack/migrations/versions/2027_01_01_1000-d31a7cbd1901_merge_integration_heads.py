"""Join the reviewed feature history with the upstream sleep migration."""

revision = "d31a7cbd1901"
down_revision = ("e73a9f6c0b21", "43bb54fc0a12")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    """Graph-only merge: Alembic restores both parent markers; no DDL to undo."""
    pass
