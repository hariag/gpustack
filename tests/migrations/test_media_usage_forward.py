"""An installed fork must receive media schema without replaying the old bundle."""

from datetime import datetime, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory


@pytest.mark.parametrize("already_created", [False, True])
def test_media_forward_carries_image_counts_and_keeps_video_ledger(already_created):
    cfg = Config()
    cfg.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "gpustack/migrations"),
    )
    script = ScriptDirectory.from_config(cfg)
    revision = script.get_revision("b1d0e634a7c2")
    assert revision.down_revision == "9d4a2b7c6e10"
    provenance = script.get_revision("a5c9d0e3b7f1")
    assert provenance.down_revision == revision.revision
    deleted_keys = script.get_revision("f4c3b7e20d19")
    assert deleted_keys.down_revision == provenance.revision
    forward = script.get_revision("e73a9f6c0b21")
    assert forward.down_revision == deleted_keys.revision
    integration = script.get_revision("d31a7cbd1901")
    assert integration.down_revision == (forward.revision, "43bb54fc0a12")
    assert script.get_heads() == [integration.revision]
    engine = sa.create_engine("sqlite://")
    tables = ("model_usages", "model_usage_details", "model_usage_details_archive")
    with engine.begin() as conn:
        for table in tables:
            conn.execute(
                sa.text(
                    f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, "
                    "operation VARCHAR(16), image_count BIGINT NOT NULL DEFAULT 0, "
                    "image_pixel_count BIGINT NOT NULL DEFAULT 0)"
                )
            )
            conn.execute(
                sa.text(f"INSERT INTO {table} VALUES (1,'IMAGE_GENERATION',3,123456)")
            )
        with Operations.context(MigrationContext.configure(conn)):
            if already_created:
                old = script.get_revision("b6e37a509d24").module
                old._upgrade_media_usage_columns()
                old._upgrade_video_usage_schema()
            revision.module.upgrade()
            ledger = sa.Table("video_usage_jobs", sa.MetaData(), autoload_with=conn)
            conn.execute(
                ledger.insert().values(
                    job_key="synthetic-video",
                    status="completed",
                    model="fixture",
                    requested_count=1,
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
            )
            revision.module.upgrade()
            revision.module.downgrade()
            provenance.module.upgrade()
        for table in tables:
            cols = {c["name"] for c in sa.inspect(conn).get_columns(table)}
            assert "image_count" not in cols and "image_pixel_count" not in cols
            assert {"media_count", "media_pixels", "input_characters"} <= cols
            row = conn.execute(
                sa.text(f"SELECT media_count,media_pixels FROM {table}")
            ).one()
            assert tuple(row) == (3, 123456)
            if table != "model_usages":
                assert "video_quantity_provenance" in cols
                assert {"media_width", "media_height", "output_duration_ms"} <= cols
        assert (
            conn.execute(sa.select(ledger.c.job_key)).scalar_one() == "synthetic-video"
        )
