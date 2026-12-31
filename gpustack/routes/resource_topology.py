"""Global six-layer resource topology query and SSE watch endpoints."""

import asyncio
import json
from typing import AsyncIterator, Optional

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from gpustack.server.deps import SessionDep, TenantContextDep
from gpustack.topology.resource_graph import (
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
    cluster_id: Optional[int] = None,
    model_id: Optional[int] = None,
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
    session: SessionDep,
    ctx: TenantContextDep,
    cluster_id: Optional[int] = None,
    model_id: Optional[int] = None,
    only_anomalies: bool = False,
    include_routes: bool = True,
    include_gpu_instances: bool = True,
    aggregate_level: str = "full",
    max_events: Optional[int] = _MAX_EVENTS_QUERY,
) -> StreamingResponse:
    """Stream debounced tenant-scoped resource topology snapshots via SSE."""

    async def _event_stream() -> AsyncIterator[str]:
        sent = 0
        last_digest: Optional[str] = None
        while max_events is None or sent < max_events:
            graph = await load_resource_topology_graph(
                session,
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
                sent += 1
                yield f"event: topology\ndata: {json.dumps(payload)}\n\n"
            if max_events is not None and sent >= max_events:
                break
            await asyncio.sleep(_DEBOUNCE_SECONDS)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
