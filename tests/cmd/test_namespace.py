"""Test the offline relabeling path without real tenants or network calls."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from tokenflash.cmd import namespace as ns
from tokenflash.schemas.catalog_source import payload_digest
from tokenflash.server.sources.core import sha256_of
from tokenflash.server import update_check
from tokenflash.server.sources import probe

SOURCE = ns.Namespace("oldstack")


@pytest.mark.parametrize("source", ["a", "", "stack.", "%_", "token", "tokenflash"])
def test_reject_ambiguous_source(source):
    with pytest.raises(ns.UpgradeError):
        ns.Namespace(source)


def test_nested_data_and_spelling():
    before = {
        "OLDSTACK_MODEL_VRAM_CLAIM": 2048,
        "labels": ["OldStack", "oldStack", "oldstack/runner", None],
        "oldstack.ai/owner": {"replicas": 2},
    }
    after = {
        "TOKENFLASH_MODEL_VRAM_CLAIM": 2048,
        "labels": ["TokenFlash", "tokenFlash", "tokenflash/runner", None],
        "tokenflash.ai/owner": {"replicas": 2},
    }
    assert SOURCE.replace(before) == after
    assert SOURCE.replace(after) == after
    assert before["labels"][0] == "OldStack"


@pytest.mark.parametrize(
    "unsafe",
    [
        {"OLDSTACK_A": 1, "TOKENFLASH_A": 2},
        {"nested": [{"api_key": "oldstack"}]},
        {"USER_PASSWORD": "OldStack"},
    ],
)
def test_stop_on_collision_or_protected_content(unsafe):
    with pytest.raises(ns.UpgradeError):
        SOURCE.replace(unsafe)


def test_unknown_fields_are_read_only():
    with pytest.raises(ns.UpgradeError, match="messages"):
        ns.validate_columns({("messages", "content"): 1})


@pytest.mark.asyncio
async def test_source_integrity_and_idempotency():
    engine = create_async_engine("sqlite+aiosqlite://")
    metadata = sa.MetaData()
    sources = sa.Table(
        "catalog_sources",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("content", sa.Text),
        sa.Column("content_hash", sa.String),
        sa.Column("remote_hash", sa.String),
        sa.Column("recipe_content", sa.Text),
        sa.Column("recipe_content_hash", sa.String),
        sa.Column("recipe_remote_hash", sa.String),
    )
    entries = sa.Table(
        "catalog_model_entries",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("payload", sa.JSON),
        sa.Column("payload_hash", sa.String),
    )
    row = {
        "content": "name: OldStack",
        "content_hash": sha256_of("name: OldStack"),
        "recipe_content": "image: oldstack/runner",
        "recipe_content_hash": sha256_of("image: oldstack/runner"),
        "remote_hash": "previous",
        "recipe_remote_hash": "previous",
    }
    try:
        async with engine.begin() as conn:
            await conn.run_sync(metadata.create_all)
            await conn.execute(sources.insert().values(**row))
            original = {"oldstack": [2]}
            await conn.execute(
                entries.insert().values(
                    payload=original, payload_hash=payload_digest(original)
                )
            )
        async with engine.connect() as conn:
            for commit in (False, True):
                tx = await conn.begin()
                tables = await ns.inspect_tables(conn)
                hits = await ns.inventory(conn, SOURCE, tables)
                assert len(hits) == 3
                await ns.rewrite(conn, SOURCE, tables, hits)
                result = (await conn.execute(sa.select(sources))).mappings().one()
                assert result["content_hash"] == sha256_of("name: TokenFlash")
                assert result["recipe_content_hash"] == sha256_of(
                    "image: tokenflash/runner"
                )
                assert result["remote_hash"] is None
                assert result["recipe_remote_hash"] is None
                assert (await conn.scalar(sa.select(entries.c.payload))) == {
                    "tokenflash": [2]
                }
                assert await conn.scalar(
                    sa.select(entries.c.payload_hash)
                ) == payload_digest({"tokenflash": [2]})
                assert await ns.inventory(conn, SOURCE, tables) == {}
                if commit:
                    await tx.commit()
                else:
                    await tx.rollback()
            assert await ns.inventory(conn, SOURCE, tables) == {}
            assert await ns.rewrite(conn, SOURCE, tables, {}) == 0
            with pytest.raises(ns.UpgradeError, match="integrity"):
                ns.rewrite_fields(
                    SOURCE,
                    entries,
                    {"payload": original, "payload_hash": "mismatch"},
                    {"payload"},
                )
            assert ns.rewrite_fields(
                SOURCE,
                entries,
                {"payload": original, "payload_hash": None},
                {"payload"},
            )["payload_hash"] == payload_digest({"tokenflash": [2]})
            with pytest.raises(ns.UpgradeError, match="integrity"):
                ns.rewrite_fields(
                    SOURCE, sources, {**row, "content_hash": "mismatch"}, {"content"}
                )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_preserve_current_and_stale_generation_status():
    engine = create_async_engine("sqlite+aiosqlite://")
    metadata = sa.MetaData()
    table = sa.Table(
        "model_instances",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("model_id", sa.Integer),
        sa.Column("spec_digest", sa.String),
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(metadata.create_all)
            for key in ("current", "auto", "stale", None):
                await conn.execute(table.insert().values(model_id=7, spec_digest=key))
            await conn.execute(table.insert().values(model_id=8, spec_digest="current"))
            count = await ns.update_generations(
                conn, table, {7: ("current", "auto")}, {7: ("new", "new-auto")}
            )
            assert count == 2
            assert list(
                (
                    await conn.execute(
                        sa.select(table.c.spec_digest).order_by(table.c.id)
                    )
                ).scalars()
            ) == ["new", "new-auto", "stale", None, "current"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [58, 128])
async def test_system_fields_preserve_suffix_and_require_width(limit):
    engine = create_async_engine("sqlite+aiosqlite://")
    metadata = sa.MetaData()
    table = sa.Table(
        "workers",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("token", sa.String(limit)),
    )
    suffix = "_" + "a" * 16 + "_" + "b" * 32
    try:
        async with engine.begin() as conn:
            await conn.run_sync(metadata.create_all)
            await conn.execute(table.insert().values(token="oldstack" + suffix))
            if limit == 58:
                with pytest.raises(ns.UpgradeError, match="migrations"):
                    await ns.reprefix(conn, SOURCE, table, "token", 1)
                assert (
                    await conn.scalar(sa.select(table.c.token)) == "oldstack" + suffix
                )
            else:
                await ns.reprefix(conn, SOURCE, table, "token", 1)
                assert (
                    await conn.scalar(sa.select(table.c.token)) == "tokenflash" + suffix
                )
                await conn.execute(table.update().values(token="oldstack_custom"))
                with pytest.raises(ns.UpgradeError, match="format"):
                    await ns.reprefix(conn, SOURCE, table, "token", 1)
                assert await conn.scalar(sa.select(table.c.token)) == "oldstack_custom"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_unconfigured_update_and_catalog_do_not_leave_host(monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("No network call is expected without a configured update service")

    monkeypatch.setattr(update_check.httpx, "AsyncClient", no_network)
    assert await update_check.do_get_update() is None
    client = SimpleNamespace(get=AsyncMock())
    with pytest.raises(ValueError, match="TOKENFLASH_OTA_SERVER_URL"):
        await probe._fetch_ota_index(client)
    client.get.assert_not_awaited()
    assert (
        probe.ota_server_base("https://mirror.example.test/v1/")
        == "https://mirror.example.test/v1"
    )


def _old_mount(host="/var/lib/oldstack"):
    return {
        "name": "oldstack-data-dir",
        "mountPath": "/var/lib/oldstack",
        "readOnly": False,
        "volumeSource": {"hostPath": {"path": host, "type": "DirectoryOrCreate"}},
    }


def test_k8s_migration_requires_host_copy_and_preserves_caller_paths():
    options = {
        "volumeMounts": [_old_mount(), {"name": "weights", "mountPath": "/models"}]
    }
    table = SimpleNamespace(name="clusters")

    def change(ns_value):
        return ns.rewrite_fields(
            ns_value, table, {"k8s_options": options}, {"k8s_options"}
        )["k8s_options"]

    with pytest.raises(ns.UpgradeError, match="k8s-data-ready"):
        change(SOURCE)
    migrated = change(ns.Namespace("oldstack", k8s_data_ready=True))
    mount = migrated["volumeMounts"][0]
    assert mount["name"] == "tokenflash-data-dir"
    assert mount["mountPath"] == "/var/lib/tokenflash"
    assert mount["volumeSource"]["hostPath"] == {
        "path": "/var/lib/tokenflash",
        "type": "DirectoryOrCreate",
    }
    assert options["volumeMounts"][0] == _old_mount()
    assert options["volumeMounts"][1] == migrated["volumeMounts"][1]
    options["volumeMounts"][0] = _old_mount("/data/tenant/a")
    assert (
        change(SOURCE)["volumeMounts"][0]["volumeSource"]["hostPath"]["path"]
        == "/data/tenant/a"
    )
    assert (
        ns.rewrite_fields(SOURCE, table, {"k8s_options": migrated}, {"k8s_options"})
        == {}
    )


def test_k8s_migration_supports_serialized_field_aliases():
    values = {
        "volume_mounts": [
            {
                "name": "oldstack-data-dir",
                "mount_path": "/var/lib/oldstack",
                "volume_source": {
                    "host_path": {"path": "/data/k8s", "type": "Directory"}
                },
            }
        ]
    }
    changed = ns._cluster_options(SOURCE, values)
    assert changed["volume_mounts"][0]["mount_path"] == "/var/lib/tokenflash"
    assert (
        changed["volume_mounts"][0]["volume_source"]
        == values["volume_mounts"][0]["volume_source"]
    )


@pytest.mark.parametrize(
    'options',
    [
        {"volumeMounts": [_old_mount("/store/oldstack/jobs")]},
        {"volumeMounts": [_old_mount(), {"name": "tokenflash-data-dir"}]},
        {"volumeMounts": [_old_mount(), {"mount_path": "/var/lib/tokenflash"}]},
        {
            "volumeMounts": [_old_mount()],
            "imageCredentials": [{"password": "oldstack"}],
        },
        {"volumeMounts": [_old_mount()], "namespace": "user-oldstack"},
        {"volumeMounts": [dict(_old_mount(), readOnly=True)]},
        {"volumeMounts": [dict(_old_mount(), mount_path="/a")]},
        {"volumeMounts": [dict(_old_mount(), volumeSource=None)]},
        {"volumeMounts": [dict(_old_mount(), name="weights")]},
        {"volumeMounts": [_old_mount()], "volume_mounts": []},
        {"volumeMounts": []},
    ],
)
def test_k8s_migration_stops_before_writing_user_controlled_fields(options):
    with pytest.raises(ns.UpgradeError):
        ns._cluster_options(ns.Namespace("oldstack", k8s_data_ready=True), options)


@pytest.mark.asyncio
async def test_k8s_db_migration_keeps_mount_order_and_replays_safely():
    engine = create_async_engine("sqlite+aiosqlite://")
    metadata = sa.MetaData()
    table = sa.Table(
        "clusters",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("k8s_options", sa.JSON),
    )
    options = {"volumeMounts": [_old_mount("/mnt/custom")], "namespace": "tenant"}
    try:
        async with engine.begin() as conn:
            await conn.run_sync(metadata.create_all)
            await conn.execute(table.insert().values(k8s_options=options))
            for i in range(2):
                hits = await ns.inventory(conn, SOURCE, metadata.tables)
                assert hits == ({("clusters", "k8s_options"): 1} if i == 0 else {})
                assert await ns.rewrite(conn, SOURCE, metadata.tables, hits) == 0
            result = (await conn.execute(sa.select(table.c.k8s_options))).scalar_one()
            assert result == ns._cluster_options(SOURCE, options)
    finally:
        await engine.dispose()
