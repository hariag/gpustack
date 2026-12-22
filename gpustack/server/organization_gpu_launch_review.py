"""Resolve a GPU launch review against fresh, locked GPUStack control-plane rows."""

import json
from dataclasses import replace
from hashlib import sha256

import sqlalchemy as sa

from gpustack.scheduler.organization_gpu_launch_plan import (
    RequestedStart, RuntimeGPU, RuntimeMember, verify_committed_gpu_launch,
)
from gpustack.scheduler.organization_gpu_placement import _epoch
from gpustack.schemas.clusters import Cluster
from gpustack.schemas.models import Model, ModelInstance, ModelInstanceStateEnum, role_effective_model
from gpustack.schemas.principals import PrincipalType
from gpustack.schemas.workers import Worker, WorkerStateEnum
from gpustack.server.organization_gpu_candidate import locked_device_claims
from gpustack.server.organization_gpu_launch_seal import read_active_launch_seal, seal
from gpustack.server.organization_gpu_stop import is_gpu_stop_frozen


def runtime_model_incarnation(model, role):
    """Digest server-authoritative model values, never the Worker request body.

    Conservatively invalidates the seal when the model row changes. The
    snapshot does not copy model config or any environment values into logs.
    """
    data = model.model_dump(mode="json")
    data["review_role"] = role
    return sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


async def _discover_worker_ids(session, owner, lease_id):
    # Keep discovery non-locking. Only Worker rows are locked first below.
    snapshot = (await session.execute(sa.select(seal.c.snapshot).where(
        seal.c.org_id == owner, seal.c.lease_id == lease_id
    ))).scalar_one_or_none()
    if snapshot is None:
        raise ValueError("No committed protected launch plan")
    try:
        workers = {
            device["worker_id"] for member in snapshot["members"] for device in member["devices"]
        }
    except (TypeError, KeyError) as exc:
        raise ValueError("Invalid protected launch plan") from exc
    if not workers:
        raise ValueError("No Worker devices in protected launch plan")
    return workers


def _runtime_devices(row, worker_by_id, epochs):
    primary = row.worker_id
    claims = list(locked_device_claims(
        row, worker_by_id[primary], epochs[primary], gpu_type=row.gpu_type
    ))
    if row.distributed_servers is not None:
        for sub in row.distributed_servers.subordinate_workers or ():
            i = sub.worker_id
            claims.extend(locked_device_claims(
                sub, worker_by_id[i], epochs[i], gpu_type=sub.gpu_type
            ))
    return tuple(
        RuntimeGPU(c.worker_id, c.worker_generation, c.device_address, c.reserved_bytes)
        for c in claims
    )


async def verify_gpu_worker_prelaunch(
    session, *, actor, server_boot_id, lease_id, request: RequestedStart
):
    """Review preflight using only the standard authenticated SYSTEM identity.

    Invoke using an authority-held private handler immediately before runtime.
    A successful preflight is not a long-lived permit or a stop observation.
    """
    if actor.kind != PrincipalType.SYSTEM or actor.worker is None or not server_boot_id:
        raise ValueError("Protected launch requires the registered Worker identity")
    caller_id = actor.worker.id
    owner = actor.worker.owner_principal_id
    cluster_id = actor.worker.cluster_id
    worker_ids = await _discover_worker_ids(session, owner, lease_id)
    if caller_id not in worker_ids:
        raise ValueError("Worker is not part of the protected launch plan")
    workers = {
        w.id: w for w in await Worker.all_by_ids(
            session, worker_ids, for_update=True, refresh=True
        )
    }
    if set(workers) != worker_ids or workers[caller_id].system_principal_id != actor.id:
        raise ValueError("Protected Worker assignment changed")
    cluster = await Cluster.one_by_id(session, cluster_id, refresh=True)
    if cluster is None or cluster.deleted_at is not None or cluster.owner_principal_id != owner:
        raise ValueError("Protected cluster ownership changed")

    # The committed lease may be locked only after Worker + ModelInstance.
    # Re-read this preliminary cohort again through the seal under those locks.
    raw = (await session.execute(sa.select(seal.c.snapshot).where(
        seal.c.org_id == owner, seal.c.lease_id == lease_id
    ))).scalar_one_or_none()
    if raw is None:
        raise ValueError("No committed protected launch plan")
    try:
        ids = {entry["instance_id"] for entry in raw["members"]}
    except (TypeError, KeyError) as exc:
        raise ValueError("Invalid protected launch cohort") from exc
    rows = {}
    for instance_id in sorted(ids):
        row = await ModelInstance.one_by_id(session, instance_id, for_update=True, refresh=True)
        if row is None:
            raise ValueError("Protected launch cohort member no longer exists")
        rows[instance_id] = row

    sealed = await read_active_launch_seal(session, organization_id=owner, lease_id=lease_id)
    if sealed is None or sealed.cluster_id != cluster_id or {m.instance_id for m in sealed.members} != ids:
        raise ValueError("Committed protected launch plan has expired or changed")
    if await is_gpu_stop_frozen(session, org_id=owner, lease_id=lease_id):
        raise ValueError("Protected launch plan is fenced for stop")
    requested = rows.get(request.instance_id)
    if requested is None or requested.state != ModelInstanceStateEnum.SCHEDULED:
        raise ValueError("Requested instance is not eligible to start")
    marker = requested.organization_gpu_launch_marker
    if (
        marker is None or marker.phase != "sealed" or marker.lease_id != lease_id
        or marker.allocation_generation != request.allocation_generation
        or marker.model_incarnation != request.model_incarnation
    ):
        raise ValueError("Current Server launch marker does not match the request")
    model = await Model.one_by_id(session, sealed.model_id, refresh=True)
    if (
        model is None or model.deleted_at is not None
        or model.cluster_id != cluster_id or model.owner_principal_id != owner
    ):
        raise ValueError("Protected model left its placement scope")
    epochs = {}
    for wid in sorted(worker_ids):
        worker = workers[wid]
        if worker.state != WorkerStateEnum.READY or worker.unreachable:
            raise ValueError("Worker is not ready for protected launch")
        epochs[wid] = await _epoch(session, worker, owner, cluster_id, server_boot_id)

    current = []
    generations = {m.instance_id: m.allocation_generation for m in sealed.members}
    for iid, row in rows.items():
        if (
            row.deleted_at is not None or row.draining_since is not None
            or row.cluster_id != cluster_id or row.owner_principal_id != owner
            or row.model_id != model.id or row.cache_config is not None
            or role_effective_model(model, row.role).extended_kv_cache is not None
            or row.worker_id not in worker_ids
            or (
                row.distributed_servers is not None
                and any(
                    local.worker_id not in worker_ids
                    for local in row.distributed_servers.subordinate_workers or ()
                )
            )
        ):
            raise ValueError("Current protected cohort placement is not eligible")
        current.append(RuntimeMember(
            iid, generations[iid], row.restart_count or 0,
            runtime_model_incarnation(model, row.role), row.role or "",
            row.worker_id, _runtime_devices(row, workers, epochs),
        ))
    return verify_committed_gpu_launch(
        sealed=sealed, current=replace(sealed, members=tuple(current)),
        request=request, worker_id=caller_id, worker_epoch=epochs[caller_id],
    )
