"""Import a legacy offline snapshot without disturbing the source or existing data."""

import sqlite3
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tokenflash.cmd import db_migration as migration


def test_sqlite_offline_copy_preserves_unrelated_files_and_wal(tmp_path):
    f = tmp_path / "database.db"
    notes = tmp_path / "tokenflash_migration_temp_keep"
    notes.write_bytes(b"keep")
    copy = tmp_path / "snapshot"
    copy.mkdir()
    conn = sqlite3.connect(f)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("CREATE TABLE numbers (id INTEGER PRIMARY KEY)")
        conn.execute("INSERT INTO numbers VALUES (12)")
        conn.commit()
        assert (tmp_path / "database.db-wal").is_file()
        snapshot = migration._copy_sqlite_file(tmp_path, copy)
        db = sqlite3.connect(snapshot)
        try:
            assert db.execute("SELECT id FROM numbers").fetchall() == [(12,)]
        finally:
            db.close()
        assert notes.read_bytes() == b"keep"
    finally:
        conn.close()


@pytest.mark.parametrize("content", [None, b"", b"not a database"])
def test_invalid_source_does_not_open_target_or_remove_other_files(
    tmp_path, monkeypatch, caplog, content
):
    if content is not None:
        (tmp_path / "database.db").write_bytes(content)
    notes = tmp_path / "tokenflash_migration_temp_keep"
    notes.write_text("preserved")
    before = set(tmp_path.iterdir())
    monkeypatch.setattr(
        migration, "init_db_engine", lambda _: pytest.fail("target accessed")
    )
    args = SimpleNamespace(
        database_url="postgresql://example:dummy123@db.example.org/test",
        migration_data_dir=str(tmp_path),
    )
    with pytest.raises(SystemExit) as error:
        migration.run(args)
    assert error.value.code == 1
    assert set(tmp_path.iterdir()) == before
    assert notes.read_text() == "preserved"
    assert "dummy123" not in caplog.text


@pytest.mark.asyncio
async def test_migrate_preserves_connection_coordinates():
    engine = await migration.init_db_engine(
        "postgresql://sample@/target?host=/tmp/example&port=52458&options=-csearch_path%3Dtest"
    )
    try:
        assert engine.url.query["host"] == "/tmp/example"
        assert engine.url.query["port"] == "52458"
        assert "options" not in engine.url.query
        assert engine.sync_engine.hide_parameters
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["ok", "late-failure", "existing-data"])
async def test_batch_import_is_atomic_and_rejects_nonempty_targets(
    tmp_path, monkeypatch, outcome
):
    monkeypatch.setattr(migration, "TARGET_TABLES", ["items", "events"])
    source = await migration.init_db_engine(f"sqlite:///{tmp_path}/source.db")
    target = await migration.init_db_engine(f"sqlite:///{tmp_path}/destination.db")

    async def no_sequences(*args):
        pass

    monkeypatch.setattr(migration, "_sync_table_sequence", no_sequences)
    try:
        async with source.begin() as db:
            await db.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY)"))
            await db.execute(text("CREATE TABLE events (id INTEGER PRIMARY KEY)"))
            await db.execute(
                text("INSERT INTO items VALUES (:n)"),
                [{"n": i} for i in range(1037)],
            )
            await db.execute(text("INSERT INTO events VALUES (7)"))
        async with target.begin() as db:
            await db.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY)"))
            check = "CHECK(id != 7)" if outcome == "late-failure" else ""
            await db.execute(
                text(f"CREATE TABLE events (id INTEGER PRIMARY KEY {check})")
            )
            if outcome == "existing-data":
                await db.execute(text("INSERT INTO events VALUES (100)"))
        if outcome == "ok":
            await migration.migrate_all_data(source, target)
        else:
            with pytest.raises(
                IntegrityError if outcome == "late-failure" else ValueError
            ):
                await migration.migrate_all_data(source, target)
        async with target.connect() as db:
            assert await db.scalar(text("SELECT COUNT(*) FROM items")) == (
                1037 if outcome == "ok" else 0
            )
            result = await db.scalar(text("SELECT MAX(id) FROM events"))
            assert (
                result == {"existing-data": 100, "late-failure": None, "ok": 7}[outcome]
            )
    finally:
        await source.dispose()
        await target.dispose()
