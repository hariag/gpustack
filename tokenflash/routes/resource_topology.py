"""Global six-layer resource topology query and SSE watch endpoints."""

import asyncio
import json
from typing import AsyncIterator, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from tokenflash.api.tenant import inventory_owner_id, inventory_scope_still_active
from tokenflash.schemas.common import DatabaseId
from tokenflash.server.db import async_session
from tokenflash.server.deps import SessionDep, TenantContextDep
from tokenflash.topology.resource_graph import (
    TopologyGraphResponse,
    load_resource_topology_graph,
)

router = APIRouter()

_DEBOUNCE_SECONDS = 0.5
_MAX_EVENTS_QUERY = Query(default=None, ge=1, le=100)


@router.get("/graph", response_model=TopologyGraphResponse)
async def get_resource_topology_graph(
    session: SessionDep,
    ctx: TenantContextDep,
    cluster_id: Optional[DatabaseId] = None,
    model_id: Optional[DatabaseId] = None,
    only_anomalies: bool = False,
    include_routes: bool = True,
    include_gpu_instances: bool = True,
    aggregate_level: str = "full",
) -> TopologyGraphResponse:
    """Return the tenant-scoped 6-layer resource topology graph."""
    return await load_resource_topology_graph(
        session,
        ctx,
        cluster_id=cluster_id,
        model_id=model_id,
        only_anomalies=only_anomalies,
        include_routes=include_routes,
        include_gpu_instances=include_gpu_instances,
        aggregate_level=aggregate_level,
    )


@router.get("/graph/watch")
async def watch_resource_topology_graph(
    request: Request,
    ctx: TenantContextDep,
    cluster_id: Optional[DatabaseId] = None,
    model_id: Optional[DatabaseId] = None,
    only_anomalies: bool = False,
    include_routes: bool = True,
    include_gpu_instances: bool = True,
    aggregate_level: str = "full",
    max_events: Optional[int] = _MAX_EVENTS_QUERY,
) -> StreamingResponse:
    """Stream debounced tenant-scoped resource topology snapshots via SSE.

    Opens a short-lived DB session per refresh tick so long-lived streams never
    pin connections from the pool or read stale identity-map snapshots.
    """

    # Reject an unauthorized watch before sending the response headers.
    inventory_owner_id(ctx)

    async def _event_stream() -> AsyncIterator[str]:
        sent = 0
        idle_ticks = 0
        last_digest: Optional[str] = None
        while max_events is None or sent < max_events:
            if await request.is_disconnected():
                break
            async with async_session() as poll_session:
                if sent and not await inventory_scope_still_active(poll_session, ctx):
                    break
                graph = await load_resource_topology_graph(
                    poll_session,
                    ctx,
                    cluster_id=cluster_id,
                    model_id=model_id,
                    only_anomalies=only_anomalies,
                    include_routes=include_routes,
                    include_gpu_instances=include_gpu_instances,
                    aggregate_level=aggregate_level,
                )
            payload = graph.model_dump(mode="json")
            digest = json.dumps(
                {"nodes": payload["nodes"], "edges": payload["edges"]},
                sort_keys=True,
            )
            if digest != last_digest or max_events is not None:
                last_digest = digest
                idle_ticks = 0
                sent += 1
                yield f"event: topology\ndata: {json.dumps(payload)}\n\n"
            else:
                idle_ticks += 1
                if idle_ticks >= 30:
                    idle_ticks = 0
                    yield ": keepalive\n\n"
            if max_events is not None and sent >= max_events:
                break
            await asyncio.sleep(_DEBOUNCE_SECONDS)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
