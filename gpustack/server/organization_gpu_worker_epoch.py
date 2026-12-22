"""Durable Worker epoch primitives; not registered as HTTP routes."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe

import sqlalchemy as sa
from sqlmodel import select

from gpustack.schemas.principals import Principal, PrincipalType
from gpustack.schemas.workers import Worker

metadata = sa.MetaData()
worker_epochs = sa.Table(
    "org_gpu_worker_epoch", metadata,
    sa.Column("worker_id", sa.BigInteger, primary_key=True),
    sa.Column("epoch", sa.String, primary_key=True),
    sa.Column("org_id", sa.BigInteger),
    sa.Column("cluster_id", sa.BigInteger),
    sa.Column("worker_principal_id", sa.BigInteger),
    sa.Column("server_boot_id", sa.String),
    sa.Column("challenge_digest", sa.String),
    sa.Column("created_at", sa.DateTime(timezone=True)),
    sa.Column("expires_at", sa.DateTime(timezone=True)),
    sa.Column("confirmed_at", sa.DateTime(timezone=True)),
    sa.Column("retired_at", sa.DateTime(timezone=True)),
)


@dataclass(frozen=True)
class PendingWorkerEpoch:
    epoch: str
    challenge: str
    expires_at: datetime


def _current(worker_id):
    return sa.and_(
        worker_epochs.c.worker_id == worker_id, worker_epochs.c.retired_at.is_(None)
    )


def _now(value):
    return value if value is not None else datetime.now(timezone.utc)


async def _active_system_principal(session, principal_id):
    row = (
        await session.exec(select(Principal.id).where(
            Principal.id == principal_id,
            Principal.kind == PrincipalType.SYSTEM,
            Principal.is_active.is_(True),
            Principal.is_admin.is_(False),
            Principal.deleted_at.is_(None),
        ))
    ).first()
    return row is not None


async def issue_locked_worker_epoch(session, worker, *, server_boot_id, now=None):
    """Call only from approved registration with the existing Worker row locked.

    Return the challenge solely to this normal registration response. Caller
    owns commit. It is not accepted as a credential and never releases leases.
    """
    if session.get_bind().dialect.name != "postgresql":
        raise ValueError("Worker epoch authority requires PostgreSQL")
    if not server_boot_id or len(server_boot_id) > 64 or worker.deleted_at is not None:
        raise ValueError("Invalid Worker epoch scope")
    ids = (worker.id, worker.owner_principal_id, worker.cluster_id, worker.system_principal_id)
    if not all(type(value) is int and value > 0 for value in ids):
        raise ValueError("Worker epoch requires established cluster and principal")
    if not await _active_system_principal(session, worker.system_principal_id):
        raise ValueError("Worker epoch requires an active SYSTEM principal")
    clock = _now(now)
    challenge = token_urlsafe(32)
    epoch = token_urlsafe(32)
    expires_at = clock + timedelta(minutes=2)
    await session.execute(sa.update(worker_epochs).where(_current(worker.id)).values(
        retired_at=clock
    ))
    await session.execute(sa.insert(worker_epochs).values(
        worker_id=worker.id, epoch=epoch, org_id=worker.owner_principal_id,
        cluster_id=worker.cluster_id, worker_principal_id=worker.system_principal_id,
        server_boot_id=server_boot_id, challenge_digest=sha256(challenge.encode()).hexdigest(),
        created_at=clock, expires_at=expires_at,
    ))
    return PendingWorkerEpoch(epoch, challenge, expires_at)


async def confirm_worker_epoch(
    session, *, authenticated_actor, epoch, challenge, server_boot_id, now=None
):
    """Confirm from an existing authenticated Worker context, never request identity."""
    if session.get_bind().dialect.name != "postgresql":
        return False
    if (
        authenticated_actor is None
        or authenticated_actor.kind != PrincipalType.SYSTEM
        or authenticated_actor.worker is None
        or not isinstance(epoch, str) or len(epoch) > 64
        or not isinstance(challenge, str) or len(challenge) > 64
        or not server_boot_id
    ):
        return False
    worker = await Worker.one_by_id(
        session, authenticated_actor.worker.id, for_update=True, refresh=True
    )
    if (
        worker is None or worker.deleted_at is not None
        or worker.system_principal_id != authenticated_actor.id
        or not await _active_system_principal(session, authenticated_actor.id)
    ):
        return False
    scope = sa.and_(
        _current(worker.id),
        worker_epochs.c.epoch == epoch,
        worker_epochs.c.org_id == worker.owner_principal_id,
        worker_epochs.c.cluster_id == worker.cluster_id,
        worker_epochs.c.worker_principal_id == authenticated_actor.id,
        worker_epochs.c.server_boot_id == server_boot_id,
    )
    record = (await session.execute(sa.select(worker_epochs).where(scope))).mappings().one_or_none()
    clock = _now(now)
    if (
        record is None
        or not record["created_at"] <= clock <= record["expires_at"]
        or not compare_digest(record["challenge_digest"], sha256(challenge.encode()).hexdigest())
    ):
        return False
    if record["confirmed_at"] is None:
        await session.execute(sa.update(worker_epochs).where(scope).values(confirmed_at=clock))
    return True
