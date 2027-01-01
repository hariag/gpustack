"""Admin-only control-plane HA status and graceful leader step-down API."""

import asyncio
from datetime import datetime, timezone
import os
from typing import Any

from fastapi import APIRouter, Request
from sqlmodel import select

from tokenflash.api.exceptions import ConflictException
from tokenflash.schemas.ha import (
    HALease,
    HALeasePublic,
    HAStatusPublic,
    ServerReplica,
    ServerReplicaPublic,
)
from tokenflash.server.deps import PlatformAdminDep, SessionDep

router = APIRouter()


def _coordinator_info(app_state) -> tuple[Any, str, bool, str]:
    coordinator = getattr(app_state, "coordinator", None)
    if coordinator is None or not getattr(coordinator, "is_distributed", False):
        return coordinator, "local", False, "local"
    name = (
        type(coordinator).__name__.replace("Coordinator", "").lower() or "distributed"
    )
    return coordinator, name, True, "active-passive"


@router.get("/status", response_model=HAStatusPublic)
async def get_ha_status(
    request: Request,
    session: SessionDep,
    ctx: PlatformAdminDep,
) -> HAStatusPublic:
    """Return active leader lease, coordinator type, and registered replicas."""
    coordinator, name, is_distributed, mode = _coordinator_info(request.app.state)
    cfg = getattr(request.app.state, "server_config", None)
    instance_id = (
        getattr(coordinator, "instance_id", None)
        or getattr(cfg, "ha_instance_id", None)
        or getattr(cfg, "server_id", None)
        or "local"
    )
    is_leader = (
        True
        if not is_distributed
        else bool(coordinator is not None and coordinator.is_leader())
    )
    lease = (
        await session.exec(select(HALease).order_by(HALease.expires_at.desc()).limit(1))
    ).first()
    replicas = (
        await session.exec(
            select(ServerReplica).order_by(ServerReplica.last_heartbeat_at.desc())
        )
    ).all()
    lease_ttl = int(getattr(cfg, "ha_lease_ttl_seconds", 30) or 30)
    stale_after = max(60, lease_ttl * 2)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    replica_items = []
    for row in replicas:
        hb = row.last_heartbeat_at
        if hb is not None and hb.tzinfo is not None:
            hb = hb.replace(tzinfo=None)
        age = (now - hb).total_seconds() if hb is not None else stale_after + 1
        item = ServerReplicaPublic.model_validate(row, from_attributes=True)
        item.status = "online" if age <= stale_after else "stale"
        replica_items.append(item)
    return HAStatusPublic(
        mode=mode,
        coordinator=name,
        is_distributed=is_distributed,
        instance_id=instance_id,
        role="leader" if is_leader else "standby",
        leader=(
            HALeasePublic.model_validate(lease, from_attributes=True)
            if lease is not None
            else None
        ),
        replicas=replica_items,
    )


def _schedule_step_down_exit(delay_seconds: float = 0.5) -> None:
    """Exit shortly after releasing leadership so leader tasks cannot linger."""
    loop = asyncio.get_running_loop()
    loop.call_later(delay_seconds, os._exit, 0)


@router.post("/step-down")
async def step_down_leader(request: Request, ctx: PlatformAdminDep):
    """Release distributed leadership so another healthy replica can take over."""
    coordinator, _name, is_distributed, _mode = _coordinator_info(request.app.state)
    if not is_distributed or coordinator is None or not coordinator.is_leader():
        raise ConflictException(message="This replica is not a distributed leader")
    await coordinator.release_leadership()
    if getattr(request.app.state, "ha_exit_on_step_down", True):
        _schedule_step_down_exit()
    return {"stepped_down": True}
