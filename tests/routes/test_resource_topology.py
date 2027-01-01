"""Unit and route tests for the 6-layer global resource topology graph."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from tokenflash.api.exceptions import ForbiddenException
from tokenflash.api.tenant import inventory_scope_still_active
from tokenflash.routes import resource_topology as topology_routes
from tokenflash.schemas.models import ModelInstanceStateEnum
from tokenflash.schemas.principals import OrgRole
from tokenflash.schemas.workers import WorkerStateEnum
from tokenflash.server.deps import get_session, get_tenant_context
from tokenflash.topology.resource_graph import (
    build_resource_topology_graph,
    load_resource_topology_graph,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("is_admin", [True, False])
async def test_scoped_inventory_excludes_shared_host_telemetry(is_admin):
    ctx = SimpleNamespace(
        current_principal_id=7,
        org_role=OrgRole.OWNER,
        is_platform_admin=is_admin,
        accessible_cluster_ids={91},
    )
    session = SimpleNamespace(
        exec=AsyncMock(return_value=SimpleNamespace(all=lambda: []))
    )
    graph = await load_resource_topology_graph(session, ctx)
    assert graph.nodes == []
    statements = [
        str(c.args[0].compile(compile_kwargs={"literal_binds": True}))
        for c in session.exec.await_args_list
    ]
    assert "owner_principal_id = 7" in statements[0]
    assert " IN (91)" not in statements[0]
    assert not any("FROM workers" in s for s in statements)


@pytest.mark.asyncio
async def test_watch_loses_access_when_owner_is_downgraded(monkeypatch):
    ctx = SimpleNamespace(
        current_principal_id=7,
        org_role=OrgRole.MEMBER,
        is_platform_admin=False,
        user=SimpleNamespace(id=9),
    )
    active = SimpleNamespace(deleted_at=None, is_active=True, id=9)
    session = SimpleNamespace(get=AsyncMock(return_value=active))
    with pytest.raises(ForbiddenException):
        await load_resource_topology_graph(session, ctx)
    ctx.org_role = OrgRole.OWNER
    monkeypatch.setattr(
        "tokenflash.api.tenant._resolve_effective_org_role",
        AsyncMock(side_effect=[OrgRole.OWNER, OrgRole.MEMBER, None]),
    )
    assert await inventory_scope_still_active(session, ctx)
    assert not await inventory_scope_still_active(session, ctx)
    assert not await inventory_scope_still_active(session, ctx)
    active.is_active = False
    assert not await inventory_scope_still_active(session, ctx)


def _sample_entities():
    clusters = [SimpleNamespace(id=1, name="c1", owner_principal_id=10)]
    workers = [
        SimpleNamespace(
            id=1,
            name="w1",
            ip="10.0.0.1",
            cluster_id=1,
            owner_principal_id=10,
            state=WorkerStateEnum.NOT_READY,
            status=SimpleNamespace(
                gpu_devices=[
                    SimpleNamespace(
                        index=0, name="A100", vendor="nvidia", state="healthy"
                    ),
                    SimpleNamespace(
                        index=1, name="A100", vendor="nvidia", state="healthy"
                    ),
                ]
            ),
        ),
        SimpleNamespace(
            id=2,
            name="w2",
            ip="10.0.0.2",
            cluster_id=1,
            owner_principal_id=10,
            state=WorkerStateEnum.READY,
            status=SimpleNamespace(
                gpu_devices=[
                    SimpleNamespace(
                        index=0, name="A100", vendor="nvidia", state="healthy"
                    )
                ]
            ),
        ),
    ]
    model_instances = [
        SimpleNamespace(
            id=100,
            name="mi-tp",
            model_id=10,
            worker_id=1,
            cluster_id=1,
            owner_principal_id=10,
            role="prefill",
            state=ModelInstanceStateEnum.RUNNING,
            gpu_indexes=[0, 1],
            distributed_servers=SimpleNamespace(
                subordinate_workers=[
                    SimpleNamespace(worker_id=2, gpu_indexes=[0]),
                ]
            ),
        )
    ]
    gpu_instances = [
        SimpleNamespace(
            id=200,
            name="gi-dev",
            cluster_id=1,
            owner_principal_id=10,
            status=SimpleNamespace(
                node_name="w2",
                phase="Ready",
                allocations=[
                    SimpleNamespace(
                        accelerators=[
                            SimpleNamespace(index=0, mode=1, allocated=50),
                        ]
                    )
                ],
            ),
        )
    ]
    models = [
        SimpleNamespace(
            id=10,
            name="llama-70b",
            cluster_id=1,
            owner_principal_id=10,
            replicas=1,
            ready_replicas=1,
        )
    ]
    routes = [SimpleNamespace(id=50, name="chat-route", owner_principal_id=10)]
    targets = [SimpleNamespace(model_id=10, route_id=50)]
    return clusters, workers, model_instances, models, routes, targets, gpu_instances


def test_topology_graph_six_layers_and_blast_radius():
    clusters, workers, mis, models, routes, targets, gis = _sample_entities()
    graph = build_resource_topology_graph(
        clusters=clusters,
        workers=workers,
        model_instances=mis,
        models=models,
        model_routes=routes,
        route_targets=targets,
        gpu_instances=gis,
    )
    by_id = {n.id: n for n in graph.nodes}
    assert {
        "cluster:1",
        "worker:1",
        "worker:2",
        "gpu:1:0",
        "gpu:1:1",
        "gpu:2:0",
        "model_instance:100",
        "gpu_instance:200",
        "model:10",
        "model_route:50",
    }.issubset(by_id.keys())

    # Cross-node subordinate worker edge + GPUInstance allocation edge.
    edge_pairs = {(e.source, e.target, e.relation) for e in graph.edges}
    assert ("gpu:1:0", "model_instance:100", "allocates") in edge_pairs
    assert ("gpu:1:1", "model_instance:100", "allocates") in edge_pairs
    assert ("worker:2", "model_instance:100", "hosts") in edge_pairs
    assert ("gpu:2:0", "model_instance:100", "allocates") in edge_pairs
    assert ("gpu:2:0", "gpu_instance:200", "allocates") in edge_pairs
    assert ("model:10", "model_route:50", "routes_to") in edge_pairs

    # Worker 1 NOT_READY propagates through GPUs -> instance -> model -> route.
    assert by_id["worker:1"].health == "unhealthy"
    assert "worker:1" in by_id["gpu:1:0"].affected_by
    assert "worker:1" in by_id["model_instance:100"].affected_by
    assert "model:10" in by_id["worker:1"].impacts
    assert by_id["model:10"].health == "degraded"
    assert by_id["model_route:50"].health == "degraded"

    # Worker-level aggregation hides GPU nodes.
    agg = build_resource_topology_graph(
        clusters=clusters,
        workers=workers,
        model_instances=mis,
        models=models,
        model_routes=routes,
        route_targets=targets,
        gpu_instances=gis,
        aggregate_level="worker",
    )
    assert all(n.node_type != "gpu_device" for n in agg.nodes)

    # only_anomalies drops healthy worker:2/gpu:2:0/gpu_instance:200.
    anom = build_resource_topology_graph(
        clusters=clusters,
        workers=workers,
        model_instances=mis,
        models=models,
        model_routes=routes,
        route_targets=targets,
        gpu_instances=gis,
        only_anomalies=True,
    )
    anom_ids = {n.id for n in anom.nodes}
    assert "worker:1" in anom_ids
    assert "gpu_instance:200" not in anom_ids


@pytest.mark.asyncio
async def test_topology_routes_and_sse_watch():
    clusters, workers, mis, models, routes, targets, gis = _sample_entities()
    fake_graph = build_resource_topology_graph(
        clusters=clusters,
        workers=workers,
        model_instances=mis,
        models=models,
        model_routes=routes,
        route_targets=targets,
        gpu_instances=gis,
    )
    app = FastAPI()
    app.include_router(topology_routes.router, prefix="/v2/topology")

    async def _fake_session():
        yield object()

    ctx = SimpleNamespace(
        is_platform_admin=True,
        org_role=OrgRole.OWNER,
        current_principal_id=10,
        user=SimpleNamespace(id=1, is_admin=True),
    )
    app.dependency_overrides[get_session] = _fake_session
    app.dependency_overrides[get_tenant_context] = lambda: ctx

    class _FakeSessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return False

    with (
        patch(
            "tokenflash.routes.resource_topology.load_resource_topology_graph",
            new=AsyncMock(return_value=fake_graph),
        ),
        patch(
            "tokenflash.routes.resource_topology.async_session",
            return_value=_FakeSessionCtx(),
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/v2/topology/graph")
            assert resp.status_code == 200
            assert resp.json()["summary"]["nodes"] == len(fake_graph.nodes)

            sse = await client.get("/v2/topology/graph/watch?max_events=1")
            assert sse.status_code == 200
            assert sse.headers["content-type"].startswith("text/event-stream")
            assert "event: topology" in sse.text
            assert '"cluster:1"' in sse.text
