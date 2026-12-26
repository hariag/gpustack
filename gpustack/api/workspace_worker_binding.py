"""Unregistered dedicated-worker metadata gate; never opens a connection."""

from dataclasses import dataclass
from datetime import datetime, timezone
from ipaddress import ip_address
from typing import Optional

from fastapi import Request
from sqlalchemy.orm import aliased
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack import envs
from gpustack.api.exceptions import ForbiddenException, NotFoundException
from gpustack.api.workspace_inference import (
    authorize_canonical_workspace_route,
    resolve_authenticated_workspace,
)
from gpustack.api.workspace_target_lookup import (
    CanonicalLocalTarget,
    select_workspace_local_target,
)
from gpustack.schemas.clusters import Cluster, ClusterProvider, ClusterStateEnum
from gpustack.schemas.config import ModelInstanceProxyModeEnum
from gpustack.schemas.models import Model, ModelInstance, ModelInstanceStateEnum
from gpustack.schemas.principals import Principal, PrincipalType
from gpustack.schemas.workers import Worker, WorkerStateEnum


@dataclass(frozen=True)
class DedicatedLabBinding:
    """One operator-verified lab cell, not accepted from the HTTP body."""

    model_id: int
    worker_id: int
    worker_principal_id: int
    cluster_id: int


@dataclass(frozen=True)
class DedicatedPilotPolicy:
    enabled: bool = False
    allowed: Optional[DedicatedLabBinding] = None
    require_reverse_tunnel: bool = False


@dataclass(frozen=True)
class VettedPilotTarget:
    active_target: CanonicalLocalTarget
    model_instance_id: int
    worker_id: int
    worker_principal_id: int
    cluster_id: int
    heartbeat_at: datetime
    vetted_at: datetime
    target_ip: str = ""
    target_port: int = 0
    worker_uuid: str = ""
    reverse_tunnel: bool = False
    restart_count: Optional[int] = None


async def bind_dedicated_workspace_worker(
    session: AsyncSession,
    active: CanonicalLocalTarget,
    *,
    policy: Optional[DedicatedPilotPolicy] = None,
    now: Optional[datetime] = None,
) -> Optional[VettedPilotTarget]:
    """Recheck catalog, keyless actor and placement immediately before future I/O.

    These DB checks do not lock a later worker connection or guarantee it
    can serve. No URL, headers, names or credentials leave this metadata gate.
    """
    if policy is None or policy.enabled is not True or policy.allowed is None:
        return None
    allowed = policy.allowed
    decision = active.decision
    if decision.api_key_id is not None or active.model_id != allowed.model_id:
        return None

    # Reload DB identity and use a fresh server-built scope, bypassing only
    # the earlier per-request context cache, not the common tenant resolver.
    actor = (
        await session.exec(
            select(Principal)
            .where(
                Principal.id == decision.actor_id,
                Principal.kind == PrincipalType.USER,
                Principal.is_active.is_(True),
                Principal.deleted_at.is_(None),
            )
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if actor is None:
        return None
    recheck = Request(
        {
            "type": "http",
            "headers": [
                (
                    b"x-organization-id",
                    str(decision.consumer_principal_id).encode("ascii"),
                )
            ],
        }
    )
    try:
        workspace = await resolve_authenticated_workspace(
            request=recheck, actor=actor, operation=decision.operation, session=session
        )
        fresh_decision = await authorize_canonical_workspace_route(
            workspace=workspace, route=decision.route, session=session
        )
    except (ForbiddenException, NotFoundException):
        return None
    if fresh_decision != decision:
        return None
    current = await select_workspace_local_target(session, decision)
    if current != active:
        return None

    return await _read_dedicated_placement(
        session,
        active,
        allowed,
        now if now is not None else datetime.now(timezone.utc),
        require_reverse_tunnel=policy.require_reverse_tunnel,
    )


async def _read_dedicated_placement(
    session: AsyncSession,
    active: CanonicalLocalTarget,
    allowed: DedicatedLabBinding,
    now: datetime,
    *,
    require_reverse_tunnel: bool,
) -> Optional[VettedPilotTarget]:
    if require_reverse_tunnel:
        transport = (
            Worker.proxy_mode == ModelInstanceProxyModeEnum.TUNNEL
        ) & Worker.proxy_address.is_not(None)
    else:
        transport = (
            Worker.proxy_mode == ModelInstanceProxyModeEnum.WORKER
        ) & Worker.proxy_address.is_(None)
    owner = active.decision.route.owner_principal_id
    worker_principal = aliased(Principal)
    # Probe every RUNNING instance of the admitted model, even if attached to
    # the wrong worker, so a foreign/ineligible sibling cannot be masked.
    rows = (
        await session.exec(
            select(
                ModelInstance.id,
                ModelInstance.port,
                ModelInstance.restart_count,
                ModelInstance.distributed_servers,
                ModelInstance.mounted_loras,
                Model.roles,
                Model.disaggregation,
                Model.lora_list,
                Model.distributed_inference_across_workers,
                Worker.maintenance,
                Worker.heartbeat_time,
                Worker.worker_uuid,
                Worker.ip,
                (
                    (Model.deleted_at.is_(None))
                    & (Model.owner_principal_id == owner)
                    & (Model.cluster_id == allowed.cluster_id)
                    & (ModelInstance.owner_principal_id == owner)
                    & (ModelInstance.cluster_id == allowed.cluster_id)
                    & (ModelInstance.worker_id == allowed.worker_id)
                    & (ModelInstance.role.is_(None))
                    & (ModelInstance.group_id.is_(None))
                    & (ModelInstance.draining_since.is_(None))
                    & (Worker.cluster_id == allowed.cluster_id)
                    & (Worker.owner_principal_id == owner)
                    & (Worker.deleted_at.is_(None))
                    & (Worker.state == WorkerStateEnum.READY)
                    & (Worker.unreachable.is_(False))
                    & (Worker.system_principal_id == allowed.worker_principal_id)
                    & transport
                    & (worker_principal.kind == PrincipalType.SYSTEM)
                    & (worker_principal.is_active.is_(True))
                    & (worker_principal.deleted_at.is_(None))
                    & (Cluster.id == allowed.cluster_id)
                    & (Cluster.owner_principal_id == owner)
                    & (Cluster.deleted_at.is_(None))
                    & (Cluster.provider == ClusterProvider.Docker)
                    & (Cluster.state == ClusterStateEnum.READY)
                ).label("verified_binding"),
            )
            .select_from(ModelInstance)
            .join(Model, Model.id == ModelInstance.model_id)
            .outerjoin(Worker, Worker.id == ModelInstance.worker_id)
            .outerjoin(
                worker_principal, worker_principal.id == Worker.system_principal_id
            )
            .outerjoin(Cluster, Cluster.id == ModelInstance.cluster_id)
            .where(
                ModelInstance.model_id == active.model_id,
                ModelInstance.state == ModelInstanceStateEnum.RUNNING,
                ModelInstance.deleted_at.is_(None),
            )
            .limit(2)
        )
    ).all()
    if len(rows) != 1:
        return None
    (
        instance_id,
        port,
        restart_count,
        topology,
        mounted_loras,
        roles,
        pd,
        loras,
        model_distributed,
        maintenance,
        heartbeat,
        worker_uuid,
        ip,
        verified,
    ) = rows[0]
    if (
        verified is not True
        or not port
        or not 0 < port <= 65535
        or mounted_loras
        or roles
        or pd
        or loras
        or model_distributed
        or (maintenance is not None and maintenance.enabled)
        or not _regular_local_topology(topology)
        or not _fresh_heartbeat(heartbeat, now)
    ):
        return None
    try:
        address = ip_address(ip)
    except ValueError:
        return None
    if (
        address.is_unspecified
        or address.is_multicast
        or getattr(address, "scope_id", None)
    ):
        return None
    return VettedPilotTarget(
        active,
        instance_id,
        allowed.worker_id,
        allowed.worker_principal_id,
        allowed.cluster_id,
        heartbeat,
        now,
        str(address),
        port,
        worker_uuid,
        require_reverse_tunnel,
        restart_count,
    )


def _regular_local_topology(topology) -> bool:
    return topology is None or (
        topology.orchestration_mode == "legacy"
        and not topology.subordinate_workers
        and topology.workloads is None
        and not topology.maintenance_pending_worker_ids
        and not topology.stop_requested
        and topology.legacy_stop is None
        and topology.router_cpu_rejection is None
        and not topology.group_recovery
    )


def _fresh_heartbeat(heartbeat: Optional[datetime], now: datetime) -> bool:
    return bool(
        heartbeat is not None
        and heartbeat.utcoffset() is not None
        and now.utcoffset() is not None
        and 0 <= (now - heartbeat).total_seconds() <= envs.WORKER_HEARTBEAT_GRACE_PERIOD
    )
