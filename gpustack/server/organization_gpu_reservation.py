"""Opt-in PostgreSQL transaction primitive for an authenticated placement plan."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum

import sqlalchemy as sa

from gpustack.server.organization_gpu_footprint import (
    PlacementMember,
    validated_footprint_bytes,
)
from gpustack.server.organization_gpu_policy import policy

metadata = sa.MetaData()
lease = sa.Table(
    "org_gpu_quota_lease", metadata,
    sa.Column("org_id", sa.BigInteger, primary_key=True),
    sa.Column("lease_id", sa.String, primary_key=True),
    sa.Column("model_id", sa.BigInteger),
    sa.Column("cluster_id", sa.BigInteger),
    sa.Column("reserved_bytes", sa.BigInteger),
    sa.Column("created_at", sa.DateTime(timezone=True)),
    sa.Column("released_at", sa.DateTime(timezone=True)),
)
member = sa.Table(
    "org_gpu_quota_member", metadata,
    sa.Column("org_id", sa.BigInteger, primary_key=True),
    sa.Column("lease_id", sa.String, primary_key=True),
    sa.Column("model_instance_id", sa.BigInteger, primary_key=True),
    sa.Column("placement_generation", sa.BigInteger),
    sa.Column("worker_id", sa.BigInteger),
    sa.Column("worker_generation", sa.String),
    sa.Column("footprint", sa.JSON),
)


class GPUReservationResult(Enum):
    RESERVED = "reserved"
    REPLAY = "replay"
    CPU_ONLY = "cpu_only"
    NOT_CONFIGURED = "not_configured"
    CONFLICT = "conflict"
    EXHAUSTED = "exhausted"


@dataclass(frozen=True)
class LockedMember:
    footprint: PlacementMember
    primary_worker_id: int
    primary_worker_generation: str


@dataclass(frozen=True)
class LockedPlacement:
    organization_id: int
    model_id: int
    cluster_id: int
    lease_id: str
    instance_ids: frozenset[int]
    members: tuple[LockedMember, ...]


def _member_rows(plan: LockedPlacement):
    rows = []
    for item in sorted(plan.members, key=lambda m: m.footprint.instance_id):
        if item.primary_worker_id <= 0 or not item.primary_worker_generation:
            raise ValueError("Missing primary Worker generation")
        rows.append(dict(
            model_instance_id=item.footprint.instance_id,
            placement_generation=item.footprint.generation,
            worker_id=item.primary_worker_id,
            worker_generation=item.primary_worker_generation,
            footprint=[
                asdict(claim) for claim in sorted(
                    item.footprint.claims,
                    key=lambda c: (c.worker_id, c.device_address),
                )
            ],
        ))
    return rows


async def reserve_locked_gpu_placement(session, plan: LockedPlacement):
    """Do not commit: persist the actual full placement in the same transaction.

    Caller must already hold Worker then ModelInstance locks. This helper
    never supplies or authenticates Worker generation, ownership, or stop.
    NOT_CONFIGURED and CONFLICT are fail-closed for opted-in GPU workloads.
    """
    if session.get_bind().dialect.name != "postgresql":
        raise ValueError("Organization GPU reservations require PostgreSQL")
    units = validated_footprint_bytes(
        plan.instance_ids, tuple(item.footprint for item in plan.members)
    )
    rows = _member_rows(plan)
    if units == 0:
        return GPUReservationResult.CPU_ONLY
    limit = (await session.execute(
        sa.select(policy.c.limit_bytes)
        .where(policy.c.org_id == plan.organization_id)
        .with_for_update()
    )).scalar_one_or_none()
    if limit is None:
        return GPUReservationResult.NOT_CONFIGURED
    scope = sa.and_(
        lease.c.org_id == plan.organization_id, lease.c.lease_id == plan.lease_id
    )
    prior = (await session.execute(
        sa.select(lease.c.model_id, lease.c.cluster_id, lease.c.reserved_bytes,
                  lease.c.released_at).where(scope)
    )).one_or_none()
    if prior is not None:
        if tuple(prior) != (plan.model_id, plan.cluster_id, units, None):
            return GPUReservationResult.CONFLICT
        existing = (await session.execute(
            sa.select(*(member.c[key] for key in rows[0]))
            .where(member.c.org_id == plan.organization_id, member.c.lease_id == plan.lease_id)
            .order_by(member.c.model_instance_id)
        )).mappings().all()
        if [dict(value) for value in existing] == rows:
            return GPUReservationResult.REPLAY
        return GPUReservationResult.CONFLICT
    active = (await session.execute(
        sa.select(sa.func.coalesce(sa.func.sum(lease.c.reserved_bytes), 0)).where(
            lease.c.org_id == plan.organization_id, lease.c.released_at.is_(None)
        )
    )).scalar_one()
    if units > limit - active:
        return GPUReservationResult.EXHAUSTED
    await session.execute(sa.insert(lease).values(
        org_id=plan.organization_id, lease_id=plan.lease_id,
        model_id=plan.model_id, cluster_id=plan.cluster_id, reserved_bytes=units,
        created_at=datetime.now(timezone.utc),
    ))
    await session.execute(sa.insert(member), [
        dict(org_id=plan.organization_id, lease_id=plan.lease_id, **row) for row in rows
    ])
    return GPUReservationResult.RESERVED
