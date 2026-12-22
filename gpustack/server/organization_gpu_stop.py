"""Unwired PostgreSQL transaction boundary for protected whole-lease release.

No API, Worker reporting hook or production evidence verifier is defined here.
The verifier must resolve an authenticated durable launch/stop journal under
the caller's ordered Worker and ModelInstance locks, not parse caller reports.
Without it an irreversible release cannot proceed.
"""

from dataclasses import asdict, dataclass
from enum import Enum
from uuid import uuid4

import sqlalchemy as sa

from gpustack.server.organization_gpu_launch_seal import _decode, _lease_matches, seal
from gpustack.server.organization_gpu_policy import policy
from gpustack.server.organization_gpu_reservation import lease

stop_fence = sa.table(
    "org_gpu_stop_fence",
    sa.column("org_id"),
    sa.column("lease_id"),
    sa.column("fence_id"),
    sa.column("roster", sa.JSON()),
    sa.column("completed_at"),
    sa.column("receipt", sa.JSON(none_as_null=True)),
)


@dataclass(frozen=True, order=True)
class FrozenMember:
    instance_id: int
    worker_id: int
    worker_epoch: str
    generation: int
    restart_count: int


@dataclass(frozen=True, order=True)
class RuntimeObject:
    member: FrozenMember
    runtime_id: str
    object_id: str


@dataclass(frozen=True, order=True)
class ObjectAbsence:
    runtime_object: RuntimeObject
    fence_id: str
    observation_id: str


@dataclass(frozen=True)
class VerifiedStop:
    # Internal adapter format. Neither these dataclasses nor receipt IDs are
    # evidence by themselves: only the registered trusted verifier can supply it.
    launched_objects: tuple[RuntimeObject, ...]
    observed_absent: tuple[ObjectAbsence, ...]
    current_worker_epochs: tuple[tuple[int, str], ...]


class GPUStopResult(Enum):
    WAITING = "waiting"
    RELEASED = "released"
    REPLAY = "replay"


async def _lock_accounting(session, org_id, lease_id):
    if session.get_bind().dialect.name != "postgresql":
        raise ValueError("Organization GPU release requires PostgreSQL")
    # Caller already holds the sorted Worker and ModelInstance locks. Keep
    # policy before lease, matching placement and quota limit writes.
    (await session.execute(sa.select(policy.c.org_id).where(
        policy.c.org_id == org_id,
    ).with_for_update())).scalar_one()
    scope = sa.and_(lease.c.org_id == org_id, lease.c.lease_id == lease_id)
    accounting = (await session.execute(sa.select(lease.c.released_at).where(
        scope,
    ).with_for_update())).one_or_none()
    if accounting is None:
        raise ValueError("Unknown protected GPU lease")
    return scope, accounting.released_at


def _scope(org_id, lease_id):
    return sa.and_(stop_fence.c.org_id == org_id, stop_fence.c.lease_id == lease_id)


def _roster(plan):
    return tuple(sorted({
        FrozenMember(p.instance_id, d.worker_id, d.worker_epoch,
                     p.allocation_generation, p.restart_count)
        for p in plan.members for d in p.devices
    }))


async def freeze_gpu_stop(session, *, org_id, lease_id):
    """Freeze a draining lease; hold every byte, even when stop is uncertain."""
    _, released_at = await _lock_accounting(session, org_id, lease_id)
    previous = (await session.execute(sa.select(stop_fence.c.fence_id).where(
        _scope(org_id, lease_id),
    ))).scalar_one_or_none()
    if previous is not None:
        return previous
    data = (await session.execute(sa.select(seal.c.snapshot).where(
        seal.c.org_id == org_id, seal.c.lease_id == lease_id,
    ))).scalar_one_or_none()
    if released_at is not None or data is None:
        raise ValueError("A current protected GPU launch seal is required")
    plan = _decode(data)
    if plan.organization_id != org_id or plan.lease_id != lease_id:
        raise ValueError("Protected launch seal scope differs")
    if not await _lease_matches(session, plan, lock=False):
        raise ValueError("Protected launch seal and reservation differ")
    members = _roster(plan)
    if not members:
        raise ValueError("Protected launch seal has no runtime cohort")
    fence_id = uuid4().hex
    await session.execute(sa.insert(stop_fence).values(
        org_id=org_id, lease_id=lease_id, fence_id=fence_id,
        roster=[asdict(m) for m in members],
    ))
    return fence_id


def _complete_receipt(roster, fence_id, proof):
    if not isinstance(proof, VerifiedStop):
        return None
    epochs = dict(proof.current_worker_epochs)
    if len(epochs) != len(proof.current_worker_epochs) or epochs != {
        m.worker_id: m.worker_epoch for m in roster
    } or any(epochs[m.worker_id] != m.worker_epoch for m in roster):
        return None
    objects = set(proof.launched_objects)
    if len(objects) != len(proof.launched_objects) or {o.member for o in objects} != set(roster):
        return None
    identities = {(o.member.worker_id, o.runtime_id, o.object_id) for o in objects}
    if len(identities) != len(objects) or any(not o.runtime_id or not o.object_id for o in objects):
        return None
    observed = {o.runtime_object for o in proof.observed_absent}
    ids = {o.observation_id for o in proof.observed_absent}
    if observed != objects or len(ids) != len(objects) or len(proof.observed_absent) != len(objects):
        return None
    if "" in ids or any(o.fence_id != fence_id for o in proof.observed_absent):
        return None
    return {"observations": [asdict(o) for o in sorted(proof.observed_absent)]}


async def release_frozen_gpu_stop(session, *, org_id, lease_id, fence_id, verify_stop=None):
    """Release once in caller's transaction, after a *live* authoritative check.

    Future verifier must run under the same lifecycle locks. It must prove no
    already-issued start can still create an object, then read authoritative
    exact launch and absence records. Never implement it using lifecycle state,
    successful preflight alone, a Worker-supplied list, or a liveness timeout.
    """
    accounting_scope, released_at = await _lock_accounting(session, org_id, lease_id)
    scope = _scope(org_id, lease_id)
    frozen = (await session.execute(sa.select(
        stop_fence.c.fence_id, stop_fence.c.roster, stop_fence.c.completed_at,
    ).where(scope).with_for_update())).one_or_none()
    if frozen is None or frozen.fence_id != fence_id:
        return GPUStopResult.WAITING
    if frozen.completed_at is not None and released_at == frozen.completed_at:
        return GPUStopResult.REPLAY
    if released_at is not None or frozen.completed_at is not None or verify_stop is None:
        return GPUStopResult.WAITING
    roster = tuple(FrozenMember(**m) for m in frozen.roster)
    receipt = _complete_receipt(roster, fence_id, await verify_stop(session, fence_id, roster))
    if receipt is None:
        return GPUStopResult.WAITING
    now = (await session.execute(sa.select(sa.func.clock_timestamp()))).scalar_one()
    await session.execute(sa.update(stop_fence).where(scope).values(completed_at=now, receipt=receipt))
    await session.execute(sa.update(lease).where(accounting_scope).values(released_at=now))
    return GPUStopResult.RELEASED


async def is_gpu_stop_frozen(session, *, org_id, lease_id):
    """Caller holds the lease lock from a successful current launch seal read."""
    return (await session.execute(sa.select(stop_fence.c.fence_id).where(
        _scope(org_id, lease_id),
    ))).scalar_one_or_none() is not None
