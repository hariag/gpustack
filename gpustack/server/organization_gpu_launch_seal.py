"""Review-only immutable persistence for a committed GPU launch plan."""

from dataclasses import asdict

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert

from gpustack.scheduler.organization_gpu_launch_plan import (
    RuntimeGPU,
    RuntimeMember,
    RuntimePlacement,
    _shape,
)
from gpustack.server.organization_gpu_reservation import lease, member

seal = sa.table(
    "org_gpu_launch_seal",
    sa.column("org_id"),
    sa.column("lease_id"),
    sa.column("snapshot", sa.JSON()),
)


def _snapshot(plan):
    value = asdict(plan)
    value["members"] = []
    for member_data in sorted(plan.members):
        item = asdict(member_data)
        item["devices"] = [asdict(d) for d in sorted(member_data.devices)]
        value["members"].append(item)
    return value


def _decode(data):
    members = tuple(
        RuntimeMember(
            **{**item, "devices": tuple(RuntimeGPU(**gpu) for gpu in item["devices"])}
        )
        for item in data["members"]
    )
    return RuntimePlacement(**{**data, "members": members})


async def _lease_matches(session, plan, *, lock):
    expected, members = _shape(plan)
    group_query = sa.select(
        lease.c.org_id, lease.c.cluster_id, lease.c.model_id,
        lease.c.lease_id, lease.c.reserved_bytes,
    ).where(
        lease.c.org_id == plan.organization_id, lease.c.lease_id == plan.lease_id,
        lease.c.released_at.is_(None),
    )
    if lock:
        group_query = group_query.with_for_update()
    group = (await session.execute(group_query)).one_or_none()
    if group is None or tuple(group) != expected:
        return False
    rows = (await session.execute(
        sa.select(
            member.c.model_instance_id, member.c.placement_generation,
            member.c.worker_id, member.c.worker_generation, member.c.footprint,
        ).where(member.c.org_id == plan.organization_id, member.c.lease_id == plan.lease_id)
    )).all()
    if {r.model_instance_id for r in rows} != set(members):
        return False
    for ident, generation, primary_worker, primary_epoch, stored in rows:
        expected_member = members[ident]
        primary = [
            d for d in expected_member.devices if d.worker_id == primary_worker
        ]
        if (
            generation != expected_member.allocation_generation
            or primary_worker != expected_member.primary_worker_id
            or not primary or any(d.worker_epoch != primary_epoch for d in primary)
        ):
            return False
        reserved = {
            (part["worker_id"], part["worker_generation"], part["device_address"], part["reserved_bytes"])
            for part in stored
        }
        footprint = {
            (device.worker_id, device.worker_epoch, device.device_uuid, device.reserved_bytes)
            for device in expected_member.devices
        }
        if len(reserved) != len(stored) or reserved != footprint:
            return False
    return True


async def persist_launch_seal(session, plan: RuntimePlacement):
    """Trusted caller stages the lease, seal and placement in one transaction."""
    if session.get_bind().dialect.name != "postgresql":
        raise ValueError("Worker launch seals require PostgreSQL")
    if not await _lease_matches(session, plan, lock=True):
        raise ValueError("The launch seal does not match the complete reserved lease")
    value = _snapshot(plan)
    await session.execute(
        insert(seal).values(org_id=plan.organization_id, lease_id=plan.lease_id, snapshot=value)
        .on_conflict_do_nothing()
    )
    persisted = (await session.execute(sa.select(seal.c.snapshot).where(
        seal.c.org_id == plan.organization_id, seal.c.lease_id == plan.lease_id,
    ))).scalar_one()
    if persisted != value:
        raise ValueError("The launch seal for this immutable reservation differs")


async def read_active_launch_seal(session, *, organization_id, lease_id):
    """Read-only; a legacy lease without a valid seal yields no launch proof."""
    if session.get_bind().dialect.name != "postgresql":
        return None
    stored = (await session.execute(sa.select(seal.c.snapshot).where(
        seal.c.org_id == organization_id, seal.c.lease_id == lease_id,
    ))).scalar_one_or_none()
    if stored is None:
        return None
    try:
        plan = _decode(stored)
        if plan.organization_id != organization_id or plan.lease_id != lease_id:
            return None
        return plan if await _lease_matches(session, plan, lock=True) else None
    except (KeyError, TypeError, ValueError):
        return None
