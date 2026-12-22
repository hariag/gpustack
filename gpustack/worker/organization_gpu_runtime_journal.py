"""Unwired Worker-local runtime intent journal for one protected managed role.

This does not call Docker, validate a Server permit, attest absence, or release
quota. The future trusted adapter must enroll the exact role and daemon,
authenticate Server permits and use this boundary for *every* create/start.
A crash leaves uncertain operations open rather than inferring failure.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import astuple, dataclass
import json
import os
from pathlib import Path
import re
import sqlite3


_OBJECT_ID = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class RuntimeScope:
    organization_id: int
    cluster_id: int
    lease_id: str
    instance_id: int
    generation: int
    worker_epoch: str
    daemon_id: str
    worker_id: int
    worker_principal_id: int
    model_incarnation: str
    plan_digest: str

    def key(self):
        for value in (
            self.organization_id, self.cluster_id, self.instance_id, self.generation,
            self.worker_id, self.worker_principal_id,
        ):
            if type(value) is not int or value <= 0:
                raise ValueError("Invalid protected runtime scope")
        _identifier(self.lease_id)
        _identifier(self.worker_epoch)
        _identifier(self.daemon_id)
        _identifier(self.model_incarnation)
        if not isinstance(self.plan_digest, str) or not _OBJECT_ID.fullmatch(self.plan_digest):
            raise ValueError("Exact runtime plan digest required")
        return json.dumps(astuple(self), separators=(",", ":"))


@dataclass(frozen=True)
class ClosedRuntimeInventory:
    """Local journal snapshot, never an authenticated absence receipt."""

    scope: RuntimeScope
    fence_id: str
    object_ids: tuple[str, ...]


def _identifier(value):
    if not isinstance(value, str) or not value or len(value) > 256 or "\x00" in value:
        raise ValueError("Invalid protected runtime identity")


class RuntimeLaunchJournal:
    """One private, trusted, persistent Worker directory; never a shared DB.

    Scope is established outside this module by the trusted adapter; there is
    no remotely supplied path or scope and no ordinary workload integration.
    The adapter must agree on the same directory/file for one runtime, and
    refuse a missing journal on recovery instead of initializing a replacement.
    """

    def __init__(self, directory: Path, *, initialize: bool = False):
        if not directory.is_absolute() or directory.resolve(strict=True) != directory:
            raise ValueError("Runtime journal directory must be an exact private path")
        if (
            not directory.is_dir() or directory.stat().st_mode & 0o077
            or directory.stat().st_uid != os.geteuid()
        ):
            raise ValueError("Runtime journal directory is not private")
        self._file = directory / "protected-runtime.sqlite3"
        if initialize:
            with self._file.open("xb"):
                self._file.chmod(0o600)
            with self._transaction() as db:
                db.execute(
                    "CREATE TABLE scopes (scope TEXT PRIMARY KEY, incarnation TEXT NOT NULL UNIQUE, fence TEXT)"
                )
                db.execute(
                    "CREATE TABLE attempts (scope TEXT NOT NULL REFERENCES scopes(scope), "
                    "attempt TEXT NOT NULL, state TEXT NOT NULL CHECK (state IN "
                    "('create-open','created','start-open','started')), "
                    "object_id TEXT UNIQUE, PRIMARY KEY(scope, attempt))"
                )
        if (
            self._file.is_symlink() or not self._file.is_file()
            or self._file.stat().st_mode & 0o077 or self._file.stat().st_uid != os.geteuid()
        ):
            raise ValueError("Protected runtime journal is unavailable")
        with self._transaction() as db:
            db.execute("SELECT scope, fence FROM scopes LIMIT 0")
            db.execute("SELECT scope, attempt, state, object_id FROM attempts LIMIT 0")

    @contextmanager
    def _transaction(self):
        db = sqlite3.connect(f"{self._file.as_uri()}?mode=rw", uri=True, timeout=3)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def enroll_reviewed_scope(self, scope: RuntimeScope):
        """Pin one generation to one Worker epoch and one daemon before use."""
        key = scope.key()
        incarnation = json.dumps((scope.instance_id, scope.generation), separators=(",", ":"))
        with self._transaction() as db:
            db.execute(
                "INSERT INTO scopes(scope, incarnation) VALUES (?, ?) ON CONFLICT(scope) DO NOTHING",
                (key, incarnation),
            )

    @staticmethod
    def _scope(db, key):
        found = db.execute("SELECT fence FROM scopes WHERE scope=?", (key,)).fetchone()
        if found is None:
            raise ValueError("Unknown protected runtime scope")
        return found[0]

    def begin_create(self, scope: RuntimeScope, attempt: str):
        key = scope.key()
        _identifier(attempt)
        with self._transaction() as db:
            if self._scope(db, key) is not None:
                raise ValueError("Protected runtime generation is closed")
            # A duplicate is never a ticket to retry an uncertain Docker call.
            db.execute(
                "INSERT INTO attempts(scope, attempt, state) VALUES (?, ?, 'create-open')",
                (key, attempt),
            )

    def record_created(self, scope: RuntimeScope, attempt: str, object_id: str):
        """Record an exact inspected immutable ID returned by the trusted adapter."""
        key = scope.key()
        _identifier(attempt)
        if not isinstance(object_id, str) or not _OBJECT_ID.fullmatch(object_id):
            raise ValueError("Exact Docker object ID is required")
        with self._transaction() as db:
            self._scope(db, key)
            row = db.execute(
                "UPDATE attempts SET state='created', object_id=? "
                "WHERE scope=? AND attempt=? AND state='create-open'",
                (object_id, key, attempt),
            )
            if row.rowcount != 1:
                raise ValueError("Unknown or completed protected create")

    def begin_start(self, scope: RuntimeScope, attempt: str, object_id: str):
        self._record_start(scope, attempt, object_id, opening=True)

    def record_started(self, scope: RuntimeScope, attempt: str, object_id: str):
        self._record_start(scope, attempt, object_id, opening=False)

    def _record_start(self, scope, attempt, object_id, *, opening):
        key = scope.key()
        _identifier(attempt)
        if not isinstance(object_id, str) or not _OBJECT_ID.fullmatch(object_id):
            raise ValueError("Exact Docker object ID is required")
        before, after = ("created", "start-open") if opening else ("start-open", "started")
        with self._transaction() as db:
            if self._scope(db, key) is not None and opening:
                raise ValueError("Protected runtime generation is closed")
            row = db.execute(
                "UPDATE attempts SET state=? WHERE scope=? AND attempt=? AND state=? AND object_id=?",
                (after, key, attempt, before, object_id),
            )
            if row.rowcount != 1:
                raise ValueError("Unknown or wrong protected start object")

    def freeze(self, scope: RuntimeScope, fence_id: str):
        key = scope.key()
        _identifier(fence_id)
        with self._transaction() as db:
            existing = self._scope(db, key)
            if existing is not None and existing != fence_id:
                raise ValueError("Protected runtime fence differs")
            db.execute("UPDATE scopes SET fence=? WHERE scope=?", (fence_id, key))

    def closed_inventory(self, scope: RuntimeScope, fence_id: str):
        key = scope.key()
        _identifier(fence_id)
        with self._transaction() as db:
            if self._scope(db, key) != fence_id:
                return None
            rows = db.execute(
                "SELECT state, object_id FROM attempts WHERE scope=? ORDER BY object_id",
                (key,),
            ).fetchall()
            if not rows or any(
                phase not in ("created", "started") or not _OBJECT_ID.fullmatch(ident or "")
                for phase, ident in rows
            ):
                return None
            return ClosedRuntimeInventory(scope, fence_id, tuple(ident for _, ident in rows))
