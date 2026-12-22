"""Review-only transactional Scheduler/VRAM reservation bridge.

Never register this in the running scheduler before protected Worker launch.
"""
from __future__ import annotations

from hashlib import sha256

import sqlalchemy as sa
from sqlmodel import select

from gpustack.schemas.models import role_effective_model
from gpustack.schemas.principals import Principal, PrincipalType
from gpustack.server.organization_gpu_candidate import locked_device_claims
from gpustack.server.organization_gpu_footprint import PlacementMember
from gpustack.server.organization_gpu_reservation import (
    GPUReservationResult, LockedMember, LockedPlacement, lease, member,
    reserve_locked_gpu_placement,
)
from gpustack.server.organization_gpu_worker_epoch import worker_epochs


async def _epoch(session, worker, owner, cluster, boot_id):
    if (
        worker.owner_principal_id != owner
        or worker.cluster_id != cluster
        or worker.deleted_at is not None
    ):
        raise ValueError("Worker is outside the protected scope")
    key = (await session.execute(
        sa.select(worker_epochs.c.epoch).where(
            worker_epochs.c.worker_id == worker.id,
            worker_epochs.c.worker_principal_id == worker.system_principal_id,
            worker_epochs.c.org_id == owner,
            worker_epochs.c.cluster_id == cluster,
            worker_epochs.c.server_boot_id == boot_id,
            worker_epochs.c.retired_at.is_(None),
            worker_epochs.c.confirmed_at.is_not(None),
        ).with_for_update()
    )).scalar_one_or_none()
    actor = (await session.exec(select(Principal.id).where(
        Principal.id == worker.system_principal_id,
        Principal.kind == PrincipalType.SYSTEM,
        Principal.is_active.is_(True),
        Principal.is_admin.is_(False),
        Principal.deleted_at.is_(None),
    ))).first()
    if not key or actor is None:
        raise ValueError("Worker has no current authenticated epoch")
    return key


async def _generations(session, scope, ids):
    rows = (await session.execute(
        sa.select(member.c.model_instance_id, member.c.placement_generation,
                  lease.c.lease_id, lease.c.released_at, lease.c.org_id,
                  lease.c.cluster_id, lease.c.model_id)
        .select_from(member.join(lease, sa.and_(
            member.c.org_id == lease.c.org_id, member.c.lease_id == lease.c.lease_id
        )))
        .where(member.c.model_instance_id.in_(sorted(ids)))
        .order_by(member.c.model_instance_id, member.c.placement_generation.desc())
    )).all()
    high = {}
    open_rows = {}
    for ident, gen, key, stopped, owner, cluster, model in rows:
        high.setdefault(ident, gen)
        if stopped is None:
            if ident in open_rows or (owner, cluster, model) != scope:
                raise ValueError("Conflicting unreleased placement")
            open_rows[ident] = (gen, key)
    if not open_rows:
        return {i: high.get(i, 0) + 1 for i in ids}, None
    if set(open_rows) != set(ids) or len({key for _, key in open_rows.values()}) != 1:
        raise ValueError("An earlier cohort has not been released")
    active_key = next(iter(open_rows.values()))[1]
    full_ids = (await session.execute(
        sa.select(member.c.model_instance_id).where(
            member.c.org_id == scope[0], member.c.lease_id == active_key
        )
    )).scalars().all()
    if frozenset(full_ids) != frozenset(ids):
        raise ValueError("Protected allocation cohort membership changed")
    return {i: value[0] for i, value in open_rows.items()}, active_key


async def reserve_and_stage_review_placement(
    session, *, authority, model, rows, candidates, workers, stage_stock_placement
):
    """The review harness owns the outer transaction and Worker/instance locks.

    stage_stock_placement must call stock apply_candidate_to_instance with
    commit=False. No independent transaction or commit is permitted here.
    """
    if not await authority.available() or not authority.boot_id:
        raise ValueError("Worker epoch authority unavailable")
    owner, cluster = model.owner_principal_id, model.cluster_id
    ids = frozenset(rows)
    if (
        not owner or not cluster or not ids or ids != frozenset(candidates)
        or getattr(model, "extended_kv_cache", None) is not None
        or any(
            row.model_id != model.id or row.cluster_id != cluster
            or row.owner_principal_id != owner for row in rows.values()
        )
    ):
        raise ValueError("Incomplete protected cohort or organization scope")
    if any(
        role_effective_model(model, row.role).extended_kv_cache is not None
        or row.cache_config is not None for row in rows.values()
    ):
        raise ValueError("Unmanaged cache in protected placement")
    worker_ids = set()
    for candidate in candidates.values():
        if candidate.overcommit or not candidate.gpu_indexes:
            raise ValueError("Only complete non-overcommit GPU candidates are in scope")
        worker_ids.add(candidate.worker.id)
        worker_ids.update(sub.worker_id for sub in candidate.subordinate_workers or ())
    if None in worker_ids or not worker_ids <= workers.keys():
        raise ValueError("A candidate Worker row is not locked")
    epochs = {
        wid: await _epoch(session, workers[wid], owner, cluster, authority.boot_id)
        for wid in sorted(worker_ids)
    }
    generations, previous_id = await _generations(session, (owner, cluster, model.id), ids)
    members = []
    for ident in sorted(ids):
        candidate = candidates[ident]
        wid = candidate.worker.id
        claims = list(locked_device_claims(
            candidate, workers[wid], epochs[wid], gpu_type=candidate.gpu_type,
        ))
        for sub in candidate.subordinate_workers or ():
            i = sub.worker_id
            claims.extend(locked_device_claims(
                sub, workers[i], epochs[i], gpu_type=sub.gpu_type,
            ))
        footprint = PlacementMember(ident, generations[ident], tuple(claims), False, False, False)
        members.append(LockedMember(footprint, wid, epochs[wid]))
    members_key = ",".join(f"{i}:{generations[i]}" for i in sorted(ids))
    lease_id = previous_id or sha256(f"{owner}/{cluster}/{model.id}/{members_key}".encode()).hexdigest()
    plan = LockedPlacement(
        owner, model.id, cluster, lease_id,
        ids, tuple(members),
    )
    result = await reserve_locked_gpu_placement(session, plan)
    if result is GPUReservationResult.REPLAY:
        return result
    if result is not GPUReservationResult.RESERVED:
        raise ValueError(f"Protected GPU placement refused: {result.value}")
    for ident in sorted(ids):
        if not await stage_stock_placement(session, model, rows[ident], candidates[ident]):
            raise ValueError("Stock placement refused; abort this quota transaction")
    return result
