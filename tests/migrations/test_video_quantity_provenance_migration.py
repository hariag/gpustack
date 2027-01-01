"""Forward-only, nullable and non-destructive video audit provenance."""

from importlib import import_module

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.dialects import mysql, postgresql
from sqlalchemy.schema import CreateColumn

migration = import_module(
    "tokenflash.migrations.versions.2026_12_31_0630-a5c9d0e3b7f1_video_quantity_provenance"
)
TABLES = ("model_usage_details", "model_usage_details_archive")


def test_upgrade_replay_preserves_old_and_new_rows(monkeypatch):
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        for name in TABLES:
            conn.execute(
                sa.text(
                    f"CREATE TABLE {name} (id INTEGER PRIMARY KEY, media_count BIGINT)"
                )
            )
            conn.execute(sa.text(f"INSERT INTO {name} VALUES (1, 2)"))
        monkeypatch.setattr(
            migration, "op", Operations(MigrationContext.configure(conn))
        )
        migration.upgrade()
        for name in TABLES:
            assert conn.execute(
                sa.text(
                    f"SELECT media_count, video_quantity_provenance IS NULL FROM {name}"
                )
            ).one() == (2, 1)
            table = sa.Table(name, sa.MetaData(), autoload_with=conn)
            conn.execute(
                table.insert().values(
                    id=2,
                    media_count=2,
                    video_quantity_provenance={"count_basis": "upstream_reported"},
                )
            )
        migration.downgrade()
        migration.upgrade()
        for name in TABLES:
            table = sa.Table(name, sa.MetaData(), autoload_with=conn)
            rows = conn.execute(sa.select(table).order_by(table.c.id)).all()
            assert rows[0].video_quantity_provenance is None
            assert rows[1].video_quantity_provenance == {
                "count_basis": "upstream_reported"
            }
            assert [row.media_count for row in rows] == [2, 2]
    engine.dispose()


def test_dialects_accept_nullable_json_without_default():
    column = sa.Column(
        "video_quantity_provenance", sa.JSON(none_as_null=True), nullable=True
    )
    for dialect in (mysql.dialect(), postgresql.dialect()):
        ddl = str(CreateColumn(column).compile(dialect=dialect)).upper()
        assert "JSON" in ddl and "NOT NULL" not in ddl and "DEFAULT" not in ddl
