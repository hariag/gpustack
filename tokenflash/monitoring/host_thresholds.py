"""Per-worker resource alert thresholds. Only the numeric limits leave the server."""

from datetime import datetime, timezone

from prometheus_client import CollectorRegistry, Gauge, generate_latest
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from tokenflash.api.exceptions import ConflictException
from tokenflash.schemas.system_settings import SystemSetting
from tokenflash.schemas.workers import Worker

_PREFIX = "host.thresholds."
_KINDS = ("cpu", "network", "storage")


class HostThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(default=0, ge=0, le=2**31 - 2)
    cpu: int = Field(default=85, ge=1, le=100)
    network: int = Field(default=80, ge=1, le=100)
    storage: int = Field(default=85, ge=1, le=100)


def _decode(row):
    if row is None:
        return HostThresholds()
    if row.format_version != 1:
        raise ConflictException(message="Unsupported resource alert configuration")
    return HostThresholds(revision=row.revision, **row.value)


async def read_thresholds(session, worker_id: int) -> HostThresholds:
    return _decode(await session.get(SystemSetting, f"{_PREFIX}{worker_id}"))


async def write_thresholds(
    session, worker_id: int, user_id: int, limits: HostThresholds
):
    """Compare-and-swap prevents an open settings panel overwriting a newer edit."""
    key = f"{_PREFIX}{worker_id}"
    values = dict(
        value=limits.model_dump(exclude={"revision"}),
        revision=limits.revision + 1,
        updated_by=user_id,
        updated_at=datetime.now(timezone.utc),
    )
    conflict = "Resource thresholds have changed. Refresh the worker and try again."
    if limits.revision == 0:
        session.add(SystemSetting(key=key, format_version=1, suspended=False, **values))
    else:
        changed = await session.execute(
            update(SystemSetting)
            .where(
                SystemSetting.key == key,
                SystemSetting.format_version == 1,
                SystemSetting.revision == limits.revision,
            )
            .values(**values)
        )
        if changed.rowcount != 1:
            await session.rollback()
            raise ConflictException(message=conflict)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictException(message=conflict) from exc
    return limits.model_copy(update={"revision": values["revision"]})


async def threshold_metrics(session) -> bytes:
    """The metrics listener never exports configuration JSON, authors or secrets."""
    registry = CollectorRegistry()
    gauge = Gauge(
        "tokenflash_host_threshold_percent",
        "Host alert threshold by resource type.",
        ["cluster_id", "worker_id", "resource"],
        registry=registry,
    )
    rows = (
        await session.exec(
            select(SystemSetting).where(SystemSetting.key.startswith(_PREFIX))
        )
    ).all()
    by_key = {row.key: row for row in rows}
    workers = (
        await session.exec(
            select(Worker.id, Worker.cluster_id).where(Worker.deleted_at.is_(None))
        )
    ).all()
    for worker_id, cluster_id in workers:
        try:
            limits = _decode(by_key.get(f"{_PREFIX}{worker_id}"))
        except (ValidationError, TypeError, ConflictException):
            continue
        for name in _KINDS:
            gauge.labels(str(cluster_id), str(worker_id), name).set(
                getattr(limits, name)
            )
    return generate_latest(registry)
