"""Reconcile media usage schema for databases already past the historical bundle.

The upstream pre-release bundle now upgrades generic media columns, carries
legacy image counters forward, and installs the asynchronous video ledger.
Already upgraded forks cannot replay b6e37a509d24, so execute its idempotent
media-only operations in a new forward revision.

Revision ID: b1d0e634a7c2
Revises: 9d4a2b7c6e10
"""
from importlib import import_module

revision = "b1d0e634a7c2"
down_revision = "9d4a2b7c6e10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bundle = import_module(
        "tokenflash.migrations.versions.2026_11_26_1000-b6e37a509d24_v2_4_0_database_changes"
    )
    bundle._upgrade_media_usage_columns()
    bundle._upgrade_video_usage_schema()


def downgrade() -> None:
    # The parent historical bundle already defines the media schema.
    # Never erase historical media counters or completed video receipts when
    # rolling back this reconciliation revision alone.
    pass
