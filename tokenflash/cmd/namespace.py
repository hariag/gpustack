"""Offline, transactional upgrade of platform-owned namespace references.

Run via python -m tokenflash.cmd.namespace. Database credentials are read only
from the environment. Reports contain table names and counts, never row values.
"""

import argparse
import asyncio
from copy import deepcopy
from dataclasses import dataclass
import json
import os
import re
import sys
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.schemas.catalog_source import payload_digest
from tokenflash.schemas.clusters import (
    DATA_DIR_MOUNT_NAME,
    DATA_DIR_MOUNT_PATH,
    DEFAULT_DATA_DIR_HOST_PATH,
)
from tokenflash.server.sources.core import sha256_of

PRODUCT = "tokenflash"
# A field omitted here is read-only, including tenant messages, audit trails,
# monetary ledgers and user-managed credentials. Any match outside the list
# stops the upgrade before commit. Add a reviewed rule for a new schema.
OWNED = {
    "clusters": {"k8s_options"},
    "cache_provider_entries": {"payload"},
    "cache_provider_sources": {"content"},
    "catalog_model_entries": {"payload"},
    "catalog_sources": {"content", "recipe_content"},
    "inference_backend_sources": {"content"},
    "inference_backends": {"default_env", "description", "version_configs"},
    "model_instances": {"model_config_snapshot"},
    "model_revisions": {"spec", "plan"},
    "models": {"env", "roles"},
}
# Only the public prefix changes. The database does the concatenation.
# Private suffixes are never read into the report or returned to the caller.
PREFIX_FIELDS = {("workers", "token"), ("clusters", "registration_token")}
PROTECTED = re.compile(
    r"(^|_)(password|secret|access_key|secret_key|token|private_key|api_key|authorization)$",
    re.I,
)


class UpgradeError(Exception):
    """An expected failure safe to show without database or request contents."""


@dataclass(frozen=True)
class Namespace:
    source: str
    k8s_data_ready: bool = False

    def __post_init__(self):
        if (
            re.fullmatch(r"[a-z][a-z0-9]{3,47}", self.source) is None
            or self.source in PRODUCT
            or PRODUCT in self.source
        ):
            raise UpgradeError("Specify a distinct lowercase source namespace.")

    def replace(self, value: Any) -> Any:
        if isinstance(value, str):
            return re.sub(re.escape(self.source), self.spelling, value, flags=re.I)
        if isinstance(value, list):
            return [self.replace(v) for v in value]
        if isinstance(value, dict):
            result = {}
            for key, entry in value.items():
                new = self.replace(key)
                if new in result:
                    raise UpgradeError("Namespace collision in a structured field.")
                if PROTECTED.search(key):
                    if self.replace(entry) != entry:
                        raise UpgradeError("Protected value requires operator review.")
                    result[new] = entry
                else:
                    result[new] = self.replace(entry)
            return result
        return value

    @staticmethod
    def spelling(match: re.Match) -> str:
        original = match.group()
        if original.islower():
            return PRODUCT
        if original.isupper():
            return "TOKENFLASH"
        if original[:1].islower():
            return "tokenFlash"
        return "TokenFlash"

    def contains(self, col):
        return sa.func.lower(sa.cast(col, sa.Text)).contains(self.source)


async def inspect_tables(conn: AsyncConnection) -> dict:
    metadata = sa.MetaData()
    await conn.run_sync(lambda sync: metadata.reflect(sync, resolve_fks=False))
    return dict(metadata.tables)


async def inventory(conn: AsyncConnection, ns: Namespace, tables: dict) -> dict:
    """A single count query per table, including nested JSON keys and arrays."""
    result = {}
    for name, table in sorted(tables.items()):
        fields = [
            c
            for c in table.columns
            if isinstance(c.type, (sa.String, sa.JSON, sa.ARRAY, sa.types.NullType))
        ]
        if not fields:
            continue
        counts = await conn.execute(
            sa.select(*(sa.func.count().filter(ns.contains(c)) for c in fields))
        )
        for column, count in zip(fields, counts.one()):
            if count:
                result[(name, column.name)] = count
    return result


def report_counts(hits: dict) -> dict:
    return {f"{t}.{k}": n for (t, k), n in sorted(hits.items())}


def validate_columns(hits: dict) -> None:
    for name, field in hits:
        if field not in OWNED.get(name, set()) and (name, field) not in PREFIX_FIELDS:
            raise UpgradeError(
                f"Unclassified data in {name}.{field}. No changes saved."
            )


def _field_key(record: dict, *keys: str) -> str:
    if not isinstance(record, dict):
        raise UpgradeError("Invalid Kubernetes volume configuration.")
    matches = [k for k in keys if k in record]
    if len(matches) != 1:
        raise UpgradeError("Missing or ambiguous Kubernetes volume field.")
    return matches[0]


def _migrate_host_path(ns: Namespace, mount: dict) -> None:
    source = mount[_field_key(mount, "volumeSource", "volume_source")]
    host = source[_field_key(source, "hostPath", "host_path")]
    if (
        not isinstance(host, dict)
        or not isinstance(host.get("path"), str)
        or not host["path"].startswith("/")
    ):
        raise UpgradeError("Missing Kubernetes data directory on host.")
    # A caller-specified path is never inferred from a string replacement.
    if host["path"] != f"/var/lib/{ns.source}":
        return
    if not ns.k8s_data_ready:
        raise UpgradeError(
            "Verify the data copy on every Kubernetes worker before using "
            "--k8s-data-ready. No changes saved."
        )
    host["path"] = DEFAULT_DATA_DIR_HOST_PATH


def _cluster_options(ns: Namespace, value: dict) -> dict:
    """Only slot zero is server owned. Never rewrite arbitrary host paths,
    image credentials, Kubernetes namespaces, selectors or other mounts.
    """
    result = deepcopy(value)
    volumes = result[_field_key(result, "volumeMounts", "volume_mounts")]
    if not isinstance(volumes, list) or not volumes:
        raise UpgradeError("Kubernetes data mount must be in the reserved slot.")
    mount = volumes[0]
    key = _field_key(mount, "mountPath", "mount_path")
    if (
        mount.get("name") != ns.source + "-data-dir"
        or mount[key] != f"/var/lib/{ns.source}"
        or mount.get("readOnly")
        or mount.get("read_only")
    ):
        raise UpgradeError("Unexpected Kubernetes data mount. Review the cluster.")
    _migrate_host_path(ns, mount)
    mount["name"] = DATA_DIR_MOUNT_NAME
    mount[key] = DATA_DIR_MOUNT_PATH
    for other in volumes[1:]:
        if (
            not isinstance(other, dict)
            or other.get("name") == DATA_DIR_MOUNT_NAME
            or other.get("mountPath") == DATA_DIR_MOUNT_PATH
            or other.get("mount_path") == DATA_DIR_MOUNT_PATH
        ):
            raise UpgradeError("Reserved Kubernetes volume collision.")
    if ns.replace(result) != result:
        raise UpgradeError("Unclassified Kubernetes setting. No changes saved.")
    return result


def rewrite_fields(ns: Namespace, table: sa.Table, row, fields: set) -> dict:
    changes = {}
    for field in fields:
        before = row[field]
        if table.name == "clusters" and field == "k8s_options":
            if ns.replace(before) == before:
                continue
            after = _cluster_options(ns, before)
        else:
            after = ns.replace(before)
        if before == after:
            continue
        changes[field] = after
        if table.name == "catalog_model_entries" and field == "payload":
            # Catalog and recipe caches use this mark to detect changes. The
            # upgrade must leave it consistent even before the server restarts.
            previous = row["payload_hash"]
            if previous is not None and previous != payload_digest(before):
                raise UpgradeError(
                    "Catalog entry integrity check failed. No changes saved."
                )
            changes["payload_hash"] = payload_digest(after)
        if field in ("content", "recipe_content"):
            digest = field + "_hash"
            if digest not in table.c:
                raise UpgradeError("Source document is missing its integrity field.")
            if row[digest] is not None and row[digest] != sha256_of(before):
                raise UpgradeError("Source integrity check failed. No changes saved.")
            changes[digest] = sha256_of(after)
            # A remote hash belongs to the previous publisher's version. Never
            # use it to claim we downloaded the locally rewritten document.
            remote = (
                "recipe_remote_hash" if field == "recipe_content" else "remote_hash"
            )
            if remote in table.c:
                changes[remote] = None
    return changes


async def rewrite_table(conn, ns, table, fields):
    pk = list(table.primary_key.columns)
    if not pk:
        raise UpgradeError(f"Missing stable key on {table.name}.")
    filter_clause = sa.or_(*(ns.contains(table.c[key]) for key in fields))
    selected = set(fields) | {
        k + "_hash" for k in ("content", "recipe_content") if k in fields
    }
    if table.name == "catalog_model_entries" and "payload" in fields:
        selected.add("payload_hash")
    if not selected.issubset(table.c.keys()):
        raise UpgradeError(f"Required source fields missing on {table.name}.")
    stmt = sa.select(*pk, *(table.c[k] for k in sorted(selected))).where(filter_clause)
    entries = (await conn.execute(stmt)).mappings().all()
    models = set()
    for row in entries:
        changes = rewrite_fields(ns, table, row, fields)
        if not changes:
            continue
        updated = await conn.execute(
            table.update()
            .where(*(col == row[col.name] for col in pk))
            .values(**changes)
        )
        if updated.rowcount != 1:
            raise UpgradeError("A row changed during the namespace upgrade.")
        if "payload_hash" in changes:
            saved = (
                await conn.execute(
                    sa.select(table.c.payload, table.c.payload_hash).where(
                        *(col == row[col.name] for col in pk)
                    )
                )
            ).one()
            if saved.payload_hash != payload_digest(saved.payload):
                raise UpgradeError(
                    "Catalog entry verification failed. No changes saved."
                )
        if table.name == "models":
            models.add(row["id"])
    return models


async def reprefix(conn, ns, table, field: str, expected: int):
    column = table.c[field]
    limit = getattr(column.type, "length", None)
    if limit is not None and limit < 128:
        raise UpgradeError("Run the latest schema migrations before relabeling.")
    prefix = ns.source + "_"
    stmt = (
        table.update()
        .where(
            sa.func.substr(column, 1, len(prefix)) == prefix,
            sa.func.length(column) == len(prefix) + 16 + 1 + 32,
            sa.func.substr(column, len(prefix) + 17, 1) == "_",
        )
        .values(
            {field: sa.literal(PRODUCT + "_") + sa.func.substr(column, len(prefix) + 1)}
        )
    )
    result = await conn.execute(stmt)
    if result.rowcount != expected:
        raise UpgradeError("Unexpected system credential format. No changes saved.")


async def generation_keys(conn, ids):
    """Match exactly the controller's pinned and auto-resolved generations."""
    if not ids:
        return {}
    from tokenflash.schemas.models import Model
    from tokenflash.server.controllers import model_spec_digest

    keys = {}
    async with AsyncSession(bind=conn, expire_on_commit=False) as session:
        for model_id in ids:
            model = await session.get(Model, model_id)
            if model is None:
                raise UpgradeError("Model disappeared during the upgrade.")
            keys[model_id] = (
                await model_spec_digest(session, model),
                await model_spec_digest(session, model, backend_version=None),
            )
    return keys


async def update_generations(conn, table, before, after) -> int:
    """Only relabel in-sync instances. Already stale generations remain stale."""
    count = 0
    for model_id, keys in before.items():
        pairs = dict(zip(keys, after[model_id]))
        updates = {src: dst for src, dst in pairs.items() if src != dst}
        if not updates:
            continue
        stmt = (
            table.update()
            .where(table.c.model_id == model_id, table.c.spec_digest.in_(updates))
            .values(spec_digest=sa.case(updates, value=table.c.spec_digest))
        )
        count += (await conn.execute(stmt)).rowcount
    return count


async def rewrite(conn, ns, tables, hits):
    validate_columns(hits)
    fields = {}
    for (name, field), count in hits.items():
        if (name, field) in PREFIX_FIELDS:
            await reprefix(conn, ns, tables[name], field, count)
        else:
            fields.setdefault(name, set()).add(field)
    ids = set()
    if "models" in fields:
        table = tables["models"]
        stmt = sa.select(table.c.id).where(
            sa.or_(*(ns.contains(table.c[k]) for k in fields["models"]))
        )
        ids = set((await conn.execute(stmt)).scalars())
    before = await generation_keys(conn, ids)
    for name, selected in fields.items():
        updated = await rewrite_table(conn, ns, tables[name], selected)
        if name == "models" and updated != ids:
            raise UpgradeError("Model selection changed during migration.")
    if not ids:
        return 0
    after = await generation_keys(conn, ids)
    return await update_generations(conn, tables["model_instances"], before, after)


async def run(url: str, ns: Namespace, mode: str) -> dict:
    if mode not in {"check", "rehearsal", "apply"}:
        raise UpgradeError("Unrecognized upgrade mode.")
    config = make_url(url)
    if config.get_backend_name() != "postgresql":
        raise UpgradeError("This offline upgrade supports PostgreSQL databases.")
    engine = create_async_engine(
        config.set(drivername="postgresql+asyncpg"), hide_parameters=True
    )
    try:
        async with engine.connect() as conn:
            tx = await conn.begin()
            try:
                await conn.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
                await conn.execute(sa.text("SET LOCAL statement_timeout = '120s'"))
                if mode == "check":
                    await conn.execute(sa.text("SET TRANSACTION READ ONLY"))
                tables = await inspect_tables(conn)
                if (
                    not {"models", "clusters", "workers", "model_instances"}
                    <= tables.keys()
                ):
                    raise UpgradeError(
                        "The target database does not match this platform."
                    )
                if mode != "check":
                    # Stable inventory and no concurrent writes during the offline
                    # transition, including tables initially free of matches.
                    quote = conn.dialect.identifier_preparer.quote
                    relation_names = ", ".join(quote(k) for k in sorted(tables))
                    await conn.exec_driver_sql(
                        f"LOCK TABLE {relation_names} IN SHARE ROW EXCLUSIVE MODE"
                    )
                hits = await inventory(conn, ns, tables)
                result = {
                    "mode": mode,
                    "tables": len(tables),
                    "before": report_counts(hits),
                }
                if mode != "check":
                    result["instance_digests"] = await rewrite(conn, ns, tables, hits)
                    remaining = await inventory(conn, ns, tables)
                    result["after"] = report_counts(remaining)
                    if remaining:
                        raise UpgradeError("Residual data detected. No changes saved.")
                if mode == "apply":
                    await tx.commit()
                else:
                    await tx.rollback()
                return result
            except BaseException:
                if tx.is_active:
                    await tx.rollback()
                raise
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="Previous product namespace")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="Read-only inventory")
    modes.add_argument("--apply", action="store_true", help="Commit after verification")
    parser.add_argument(
        "--k8s-data-ready",
        action="store_true",
        help="Confirm the default data directory has been copied and verified on all affected Kubernetes workers",
    )
    args = parser.parse_args()
    mode = "apply" if args.apply else "check" if args.check else "rehearsal"
    try:
        url = os.environ.get("TOKENFLASH_DATABASE_URL")
        if not url:
            raise UpgradeError("Set TOKENFLASH_DATABASE_URL on the offline host.")
        result = asyncio.run(
            run(url, Namespace(args.source, k8s_data_ready=args.k8s_data_ready), mode)
        )
    except UpgradeError as exc:
        print(exc, file=sys.stderr)
        return 1
    except Exception as exc:
        print(
            f"Upgrade aborted ({type(exc).__name__}). Check database readiness.",
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result, sort_keys=True))
    return int(mode == "check" and bool(result["before"]))


if __name__ == "__main__":
    raise SystemExit(main())
