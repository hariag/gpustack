"""Trusted single-Server control-plane policy; never authorizes scheduling itself."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
import os
import stat

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, Field
from typing import Annotated, Literal

from gpustack.server import db

_LOCK = 712946602930817102
_MAX_FILE_BYTES = 16384
Positive = Annotated[int, Field(strict=True, gt=0, le=(1 << 63) - 1)]


class Enrollment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    worker_id: Positive
    organization_id: Positive
    cluster_id: Positive


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topology: Literal["isolated-single-server"]
    workers: Annotated[list[Enrollment], Field(min_length=1, max_length=128)]


def load_epoch_enrollment(path: Path) -> dict[int, tuple[int, int]]:
    if not path.is_absolute() or not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "getuid"):
        raise ValueError("Worker epoch review requires an absolute secured Unix manifest")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as manifest:
        info = os.fstat(manifest.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600
            or not 0 < info.st_size <= _MAX_FILE_BYTES
        ):
            raise ValueError("Worker epoch manifest must be owner-only mode 0600")
        data = manifest.read(_MAX_FILE_BYTES + 1)
    if len(data) > _MAX_FILE_BYTES:
        raise ValueError("Worker epoch manifest is too large")
    parsed = Manifest.model_validate_json(data)
    enrollment = {
        e.worker_id: (e.organization_id, e.cluster_id) for e in parsed.workers
    }
    if len(enrollment) != len(parsed.workers):
        raise ValueError("Duplicate Worker in epoch review enrollment")
    return enrollment


@dataclass
class EpochServerAuthority:
    """Holds a dedicated transaction-scoped PostgreSQL lock for its lifetime."""

    _connection: object = None
    _owner_pid: int | None = None

    def __post_init__(self):
        self._check_lock = asyncio.Lock()

    @asynccontextmanager
    async def hold(self):
        engine = db.engine
        if engine is None or engine.dialect.name != "postgresql":
            raise RuntimeError("Worker epoch review requires PostgreSQL")
        async with engine.connect() as connection, connection.begin():
            owned = (await connection.execute(
                sa.text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": _LOCK}
            )).scalar_one()
            if owned is not True:
                raise RuntimeError("Another Server already owns Worker epoch review")
            self._owner_pid = (await connection.execute(
                sa.text("SELECT pg_backend_pid()")
            )).scalar_one()
            self._connection = connection
            try:
                yield
            finally:
                self._connection = None
                self._owner_pid = None

    async def available(self) -> bool:
        async with self._check_lock:
            connection = self._connection
            if connection is None or connection.invalidated or not connection.in_transaction():
                return False
            try:
                pid = (await connection.execute(sa.text("SELECT pg_backend_pid()"))).scalar_one()
            except sa.exc.SQLAlchemyError:
                return False
            return (connection is self._connection) and pid == self._owner_pid


@asynccontextmanager
async def hold_optional_epoch_authority(authority: EpochServerAuthority | None):
    if authority is None:
        yield
    else:
        async with authority.hold():
            yield
