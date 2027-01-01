"""Six-layer global resource topology graph builder and blast-radius propagator."""

from collections import defaultdict, deque
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, Field
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.tenant import _accessible_clusters
from gpustack.schemas.clusters import Cluster
from gpustack.schemas.gpu_instances import GPUInstance
from gpustack.schemas.model_routes import ModelRoute, ModelRouteTarget
from gpustack.schemas.models import Model, ModelInstance, ModelInstanceStateEnum
from gpustack.schemas.workers import Worker, WorkerStateEnum


class TopologyHealthEnum(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"


class TopologyNodeTypeEnum(str, Enum):
    CLUSTER = "cluster"
    WORKER = "worker"
    GPU_DEVICE = "gpu_device"
    GPU_INSTANCE = "gpu_instance"
    MODEL_INSTANCE = "model_instance"
    MODEL = "model"
    MODEL_ROUTE = "model_route"


class TopologyNode(BaseModel):
    id: str
    node_type: str
    label: str
    health: str = TopologyHealthEnum.HEALTHY.value
    owner_principal_id: Optional[int] = None
    cluster_id: Optional[int] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    affected_by: List[str] = Field(default_factory=list)
    impacts: List[str] = Field(default_factory=list)


class TopologyEdge(BaseModel):
    id: str
    source: str
    target: str
    relation: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class TopologyGraphResponse(BaseModel):
    nodes: List[TopologyNode]
    edges: List[TopologyEdge]
    summary: Dict[str, int]
    generated_at: datetime


_HEALTH_RANK = {
    TopologyHealthEnum.HEALTHY.value: 0,
    TopologyHealthEnum.DEGRADED.value: 1,
    TopologyHealthEnum.UNHEALTHY.value: 2,
}


def _worst_health(a: str, b: str) -> str:
    return a if _HEALTH_RANK.get(a, 0) >= _HEALTH_RANK.get(b, 0) else b


def _worker_health(worker: Any) -> str:
    state = getattr(worker, "state", None)
    val = getattr(state, "value", state)
    if val == WorkerStateEnum.READY.value:
        return TopologyHealthEnum.HEALTHY.value
    if val in (WorkerStateEnum.NOT_READY.value, WorkerStateEnum.UNREACHABLE.value):
        return TopologyHealthEnum.UNHEALTHY.value
    return TopologyHealthEnum.DEGRADED.value


def _gpu_metrics(gpu: Any) -> Dict[str, Any]:
    mem = getattr(gpu, "memory", None)
    core = getattr(gpu, "core", None)
    mem_total = getattr(mem, "total", None) if mem is not None else None
    mem_used = getattr(mem, "used", None) if mem is not None else None
    mem_alloc = getattr(mem, "allocated", None) if mem is not None else None
    mem_util = getattr(mem, "utilization_rate", None) if mem is not None else None
    if mem_util is None and mem_total:
        used_or_alloc = mem_used if mem_used is not None else mem_alloc
        if used_or_alloc is not None:
            mem_util = round((float(used_or_alloc) / float(mem_total)) * 100.0, 2)
    core_util = getattr(core, "utilization_rate", None) if core is not None else None
    temp = getattr(gpu, "temperature", None)
    power_used = getattr(gpu, "power_used", None)
    return {
        "memory_total": mem_total,
        "memory_used": mem_used,
        "memory_allocated": mem_alloc,
        "memory_utilization_pct": mem_util,
        "core_utilization_pct": core_util,
        "temperature": temp,
        "power_used": power_used,
    }


def _gpu_health(gpu: Any, worker_health: str) -> tuple[str, Optional[str]]:
    if worker_health == TopologyHealthEnum.UNHEALTHY.value:
        return TopologyHealthEnum.UNHEALTHY.value, "worker_unhealthy"
    state = getattr(gpu, "state", None)
    if state is not None and str(state).lower() in ("unhealthy", "error", "fault"):
        return TopologyHealthEnum.UNHEALTHY.value, f"device_{str(state).lower()}"
    metrics = _gpu_metrics(gpu)
    reasons: List[str] = []
    if metrics["temperature"] is not None and metrics["temperature"] >= 90:
        reasons.append("high_temperature")
    if (
        metrics["memory_utilization_pct"] is not None
        and metrics["memory_utilization_pct"] >= 95.0
    ):
        reasons.append("memory_overloaded")
    if (
        metrics["core_utilization_pct"] is not None
        and metrics["core_utilization_pct"] >= 95.0
    ):
        reasons.append("core_overloaded")
    if reasons:
        return TopologyHealthEnum.DEGRADED.value, ",".join(reasons)
    return TopologyHealthEnum.HEALTHY.value, None


def _model_instance_health(instance: Any) -> str:
    state = getattr(instance, "state", None)
    val = getattr(state, "value", state)
    if val == ModelInstanceStateEnum.RUNNING.value:
        return TopologyHealthEnum.HEALTHY.value
    if val in (
        ModelInstanceStateEnum.ERROR.value,
        ModelInstanceStateEnum.UNREACHABLE.value,
    ):
        return TopologyHealthEnum.UNHEALTHY.value
    return TopologyHealthEnum.DEGRADED.value


def _gpu_instance_health(instance: Any) -> str:
    status = getattr(instance, "status", None)
    phase = getattr(status, "phase", None) if status is not None else None
    if phase == "Ready":
        return TopologyHealthEnum.HEALTHY.value
    if phase and (phase == "NotReady" or phase.endswith("Failed")):
        return TopologyHealthEnum.UNHEALTHY.value
    return TopologyHealthEnum.DEGRADED.value


def _model_health(model: Any) -> str:
    replicas = int(getattr(model, "replicas", 0) or 0)
    ready = int(getattr(model, "ready_replicas", 0) or 0)
    if replicas > 0 and ready == 0:
        return TopologyHealthEnum.UNHEALTHY.value
    if ready < replicas:
        return TopologyHealthEnum.DEGRADED.value
    return TopologyHealthEnum.HEALTHY.value


def _add_edge(
    edges: Dict[str, TopologyEdge],
    source: str,
    target: str,
    relation: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    edge_id = f"{source}->{relation}->{target}"
    if edge_id not in edges:
        edges[edge_id] = TopologyEdge(
            id=edge_id,
            source=source,
            target=target,
            relation=relation,
            metadata=metadata or {},
        )


def _add_worker_and_gpu_nodes(
    workers: Sequence[Any],
    nodes: Dict[str, TopologyNode],
    edges: Dict[str, TopologyEdge],
    *,
    aggregate_worker: bool,
) -> Tuple[Dict[Tuple[Optional[int], str], int], Dict[int, str]]:
    worker_by_cluster_name: Dict[Tuple[Optional[int], str], int] = {}
    worker_health_map: Dict[int, str] = {}
    for worker in workers:
        wid = worker.id
        if wid is None:
            continue
        cid = getattr(worker, "cluster_id", None)
        w_health = _worker_health(worker)
        worker_health_map[wid] = w_health
        if getattr(worker, "name", None):
            worker_by_cluster_name[(cid, worker.name)] = wid
        w_node_id = f"worker:{wid}"
        nodes[w_node_id] = TopologyNode(
            id=w_node_id,
            node_type=TopologyNodeTypeEnum.WORKER.value,
            label=worker.name,
            health=w_health,
            owner_principal_id=getattr(worker, "owner_principal_id", None),
            cluster_id=cid,
            metadata={
                "worker_id": wid,
                "ip": getattr(worker, "ip", None),
                "state": getattr(
                    getattr(worker, "state", None),
                    "value",
                    getattr(worker, "state", None),
                ),
            },
        )
        if cid is not None and f"cluster:{cid}" in nodes:
            _add_edge(edges, f"cluster:{cid}", w_node_id, "contains")
        if aggregate_worker:
            continue
        status = getattr(worker, "status", None)
        gpu_devices = getattr(status, "gpu_devices", None) or []
        gpu_models = sorted(
            {str(g.name) for g in gpu_devices if getattr(g, "name", None)}
        )
        nodes[w_node_id].metadata["gpu_count"] = len(gpu_devices)
        nodes[w_node_id].metadata["gpu_models"] = gpu_models
        for gpu in gpu_devices:
            gidx = getattr(gpu, "index", None)
            if gidx is None:
                continue
            g_node_id = f"gpu:{wid}:{gidx}"
            g_health, overload_reason = _gpu_health(gpu, w_health)
            g_metrics = _gpu_metrics(gpu)
            g_meta = {
                "worker_id": wid,
                "gpu_index": gidx,
                "name": getattr(gpu, "name", None),
                "vendor": getattr(gpu, "vendor", None),
                **g_metrics,
            }
            if overload_reason is not None:
                g_meta["overload_reason"] = overload_reason
            nodes[g_node_id] = TopologyNode(
                id=g_node_id,
                node_type=TopologyNodeTypeEnum.GPU_DEVICE.value,
                label=f"{worker.name}:GPU{gidx}",
                health=g_health,
                owner_principal_id=getattr(worker, "owner_principal_id", None),
                cluster_id=cid,
                metadata=g_meta,
            )
            _add_edge(edges, w_node_id, g_node_id, "has_gpu")
    return worker_by_cluster_name, worker_health_map


def _add_model_instance_nodes(
    model_instances: Sequence[Any],
    nodes: Dict[str, TopologyNode],
    edges: Dict[str, TopologyEdge],
    *,
    aggregate_worker: bool,
) -> None:
    for inst in model_instances:
        iid = inst.id
        if iid is None:
            continue
        mi_node_id = f"model_instance:{iid}"
        wid = getattr(inst, "worker_id", None)
        mid = getattr(inst, "model_id", None)
        cid = getattr(inst, "cluster_id", None)
        nodes[mi_node_id] = TopologyNode(
            id=mi_node_id,
            node_type=TopologyNodeTypeEnum.MODEL_INSTANCE.value,
            label=inst.name,
            health=_model_instance_health(inst),
            owner_principal_id=getattr(inst, "owner_principal_id", None),
            cluster_id=cid,
            metadata={
                "model_instance_id": iid,
                "model_id": mid,
                "worker_id": wid,
                "role": getattr(inst, "role", None),
                "state": getattr(
                    getattr(inst, "state", None),
                    "value",
                    getattr(inst, "state", None),
                ),
            },
        )
        if wid is not None and f"worker:{wid}" in nodes:
            _add_edge(edges, f"worker:{wid}", mi_node_id, "hosts")
            if not aggregate_worker:
                for gidx in getattr(inst, "gpu_indexes", None) or []:
                    g_node_id = f"gpu:{wid}:{gidx}"
                    if g_node_id in nodes:
                        _add_edge(edges, g_node_id, mi_node_id, "allocates")
        dist = getattr(inst, "distributed_servers", None)
        sub_workers = getattr(dist, "subordinate_workers", None) or []
        for sw in sub_workers:
            sw_id = getattr(sw, "worker_id", None)
            if sw_id is None:
                continue
            if f"worker:{sw_id}" in nodes:
                _add_edge(
                    edges,
                    f"worker:{sw_id}",
                    mi_node_id,
                    "hosts",
                    {"subordinate": True},
                )
            if not aggregate_worker:
                for gidx in getattr(sw, "gpu_indexes", None) or []:
                    g_node_id = f"gpu:{sw_id}:{gidx}"
                    if g_node_id in nodes:
                        _add_edge(
                            edges,
                            g_node_id,
                            mi_node_id,
                            "allocates",
                            {"subordinate": True},
                        )
        if mid is not None and f"model:{mid}" in nodes:
            _add_edge(edges, mi_node_id, f"model:{mid}", "serves")


def _add_gpu_instance_nodes(
    gpu_instances: Sequence[Any],
    worker_by_cluster_name: Dict[Tuple[Optional[int], str], int],
    nodes: Dict[str, TopologyNode],
    edges: Dict[str, TopologyEdge],
    *,
    aggregate_worker: bool,
) -> None:
    for gi in gpu_instances:
        gid = gi.id
        if gid is None:
            continue
        cid = getattr(gi, "cluster_id", None)
        status = getattr(gi, "status", None)
        node_name = getattr(status, "node_name", None) if status is not None else None
        gi_node_id = f"gpu_instance:{gid}"
        nodes[gi_node_id] = TopologyNode(
            id=gi_node_id,
            node_type=TopologyNodeTypeEnum.GPU_INSTANCE.value,
            label=gi.name,
            health=_gpu_instance_health(gi),
            owner_principal_id=getattr(gi, "owner_principal_id", None),
            cluster_id=cid,
            metadata={
                "gpu_instance_id": gid,
                "node_name": node_name,
                "phase": getattr(status, "phase", None) if status is not None else None,
            },
        )
        wid = (
            worker_by_cluster_name.get((cid, node_name))
            if node_name is not None
            else None
        )
        if wid is None or f"worker:{wid}" not in nodes:
            continue
        _add_edge(edges, f"worker:{wid}", gi_node_id, "hosts")
        if aggregate_worker or status is None:
            continue
        for group in getattr(status, "allocations", None) or []:
            for accel in getattr(group, "accelerators", None) or []:
                g_node_id = f"gpu:{wid}:{accel.index}"
                if g_node_id in nodes:
                    _add_edge(
                        edges,
                        g_node_id,
                        gi_node_id,
                        "allocates",
                        {
                            "mode": getattr(accel, "mode", None),
                            "allocated": getattr(accel, "allocated", None),
                        },
                    )


def _propagate_blast_radius(
    nodes: Dict[str, TopologyNode],
    edges: Dict[str, TopologyEdge],
) -> None:
    outgoing: Dict[str, List[str]] = defaultdict(list)
    for edge in edges.values():
        outgoing[edge.source].append(edge.target)

    affected_by: Dict[str, Set[str]] = defaultdict(set)
    impacts: Dict[str, Set[str]] = defaultdict(set)

    unhealthy_sources = [
        nid
        for nid, node in nodes.items()
        if node.health != TopologyHealthEnum.HEALTHY.value
    ]
    for origin_id in unhealthy_sources:
        origin_health = nodes[origin_id].health
        queue: deque[str] = deque(outgoing.get(origin_id, ()))
        visited: Set[str] = {origin_id}
        while queue:
            cur = queue.popleft()
            if cur in visited or cur not in nodes:
                continue
            visited.add(cur)
            affected_by[cur].add(origin_id)
            impacts[origin_id].add(cur)
            cur_node = nodes[cur]
            propagated = (
                origin_health
                if cur_node.node_type
                in (
                    TopologyNodeTypeEnum.GPU_DEVICE.value,
                    TopologyNodeTypeEnum.MODEL_INSTANCE.value,
                    TopologyNodeTypeEnum.GPU_INSTANCE.value,
                )
                else TopologyHealthEnum.DEGRADED.value
            )
            cur_node.health = _worst_health(cur_node.health, propagated)
            for nxt in outgoing.get(cur, ()):
                if nxt not in visited:
                    queue.append(nxt)

    for nid, node in nodes.items():
        node.affected_by = sorted(affected_by.get(nid, set()))
        node.impacts = sorted(impacts.get(nid, set()))


def _filter_by_model(
    model_id: int,
    nodes: Dict[str, TopologyNode],
    edges: Dict[str, TopologyEdge],
) -> Tuple[Dict[str, TopologyNode], Dict[str, TopologyEdge]]:
    root = f"model:{model_id}"
    if root not in nodes:
        return {}, {}
    incoming: Dict[str, List[str]] = defaultdict(list)
    outgoing: Dict[str, List[str]] = defaultdict(list)
    for edge in edges.values():
        incoming[edge.target].append(edge.source)
        outgoing[edge.source].append(edge.target)
    keep: Set[str] = {root}
    up_q: deque[str] = deque([root])
    while up_q:
        cur = up_q.popleft()
        for src in incoming.get(cur, ()):
            if src not in keep:
                keep.add(src)
                up_q.append(src)
    for dst in outgoing.get(root, ()):
        if dst in nodes and nodes[dst].node_type == "model_route":
            keep.add(dst)
    return (
        {nid: n for nid, n in nodes.items() if nid in keep},
        {eid: e for eid, e in edges.items() if e.source in keep and e.target in keep},
    )


def build_resource_topology_graph(
    *,
    clusters: Sequence[Any],
    workers: Sequence[Any],
    model_instances: Sequence[Any],
    models: Sequence[Any],
    model_routes: Sequence[Any] = (),
    route_targets: Sequence[Any] = (),
    gpu_instances: Sequence[Any] = (),
    cluster_id: Optional[int] = None,
    model_id: Optional[int] = None,
    only_anomalies: bool = False,
    include_routes: bool = True,
    include_gpu_instances: bool = True,
    aggregate_level: str = "full",
) -> TopologyGraphResponse:
    """Build the 6-layer resource topology graph with health & blast radius."""
    aggregate_worker = aggregate_level == "worker"
    nodes: Dict[str, TopologyNode] = {}
    edges: Dict[str, TopologyEdge] = {}

    sc_clusters = (
        [c for c in clusters if c.id == cluster_id]
        if cluster_id is not None
        else list(clusters)
    )
    sc_workers = (
        [w for w in workers if getattr(w, "cluster_id", None) == cluster_id]
        if cluster_id is not None
        else list(workers)
    )
    sc_mis = (
        [mi for mi in model_instances if getattr(mi, "cluster_id", None) == cluster_id]
        if cluster_id is not None
        else list(model_instances)
    )
    sc_gis = (
        [gi for gi in gpu_instances if getattr(gi, "cluster_id", None) == cluster_id]
        if cluster_id is not None
        else list(gpu_instances)
    )

    for cluster in sc_clusters:
        if cluster.id is None:
            continue
        nodes[f"cluster:{cluster.id}"] = TopologyNode(
            id=f"cluster:{cluster.id}",
            node_type=TopologyNodeTypeEnum.CLUSTER.value,
            label=cluster.name,
            health=TopologyHealthEnum.HEALTHY.value,
            owner_principal_id=getattr(cluster, "owner_principal_id", None),
            cluster_id=cluster.id,
            metadata={"cluster_id": cluster.id},
        )

    sc_model_ids = {
        getattr(mi, "model_id", None)
        for mi in sc_mis
        if getattr(mi, "model_id", None) is not None
    }
    sc_models = (
        [
            m
            for m in models
            if getattr(m, "cluster_id", None) == cluster_id or m.id in sc_model_ids
        ]
        if cluster_id is not None
        else list(models)
    )
    for model in sc_models:
        if model.id is None:
            continue
        nodes[f"model:{model.id}"] = TopologyNode(
            id=f"model:{model.id}",
            node_type=TopologyNodeTypeEnum.MODEL.value,
            label=model.name,
            health=_model_health(model),
            owner_principal_id=getattr(model, "owner_principal_id", None),
            cluster_id=getattr(model, "cluster_id", None),
            metadata={
                "model_id": model.id,
                "replicas": getattr(model, "replicas", 0),
                "ready_replicas": getattr(model, "ready_replicas", 0),
            },
        )

    worker_by_cluster_name, _ = _add_worker_and_gpu_nodes(
        sc_workers, nodes, edges, aggregate_worker=aggregate_worker
    )
    _add_model_instance_nodes(sc_mis, nodes, edges, aggregate_worker=aggregate_worker)
    if include_gpu_instances:
        _add_gpu_instance_nodes(
            sc_gis,
            worker_by_cluster_name,
            nodes,
            edges,
            aggregate_worker=aggregate_worker,
        )

    if include_routes:
        for route in model_routes:
            if route.id is None:
                continue
            nodes[f"model_route:{route.id}"] = TopologyNode(
                id=f"model_route:{route.id}",
                node_type=TopologyNodeTypeEnum.MODEL_ROUTE.value,
                label=route.name,
                health=TopologyHealthEnum.HEALTHY.value,
                owner_principal_id=getattr(route, "owner_principal_id", None),
                metadata={"model_route_id": route.id},
            )
        for target in route_targets:
            t_mid = getattr(target, "model_id", None)
            t_rid = getattr(target, "route_id", None)
            if t_mid is not None and t_rid is not None:
                if f"model:{t_mid}" in nodes and f"model_route:{t_rid}" in nodes:
                    _add_edge(
                        edges,
                        f"model:{t_mid}",
                        f"model_route:{t_rid}",
                        "routes_to",
                    )

    _propagate_blast_radius(nodes, edges)

    if model_id is not None:
        nodes, edges = _filter_by_model(model_id, nodes, edges)
    if only_anomalies:
        keep_ids = {
            nid
            for nid, node in nodes.items()
            if node.health != TopologyHealthEnum.HEALTHY.value
            or node.affected_by
            or node.impacts
        }
        nodes = {nid: n for nid, n in nodes.items() if nid in keep_ids}
        edges = {
            eid: e
            for eid, e in edges.items()
            if e.source in keep_ids and e.target in keep_ids
        }

    summary: Dict[str, int] = {
        "nodes": len(nodes),
        "edges": len(edges),
        "healthy": sum(
            1 for n in nodes.values() if n.health == TopologyHealthEnum.HEALTHY.value
        ),
        "degraded": sum(
            1 for n in nodes.values() if n.health == TopologyHealthEnum.DEGRADED.value
        ),
        "unhealthy": sum(
            1 for n in nodes.values() if n.health == TopologyHealthEnum.UNHEALTHY.value
        ),
    }
    return TopologyGraphResponse(
        nodes=list(nodes.values()),
        edges=list(edges.values()),
        summary=summary,
        generated_at=datetime.now(timezone.utc),
    )


async def load_resource_topology_graph(
    session: AsyncSession,
    ctx: Any,
    *,
    cluster_id: Optional[int] = None,
    model_id: Optional[int] = None,
    only_anomalies: bool = False,
    include_routes: bool = True,
    include_gpu_instances: bool = True,
    aggregate_level: str = "full",
) -> TopologyGraphResponse:
    """Load tenant-scoped entities from DB and build the resource topology graph."""
    if ctx.is_platform_admin:
        clusters = (
            await session.exec(select(Cluster).where(Cluster.deleted_at.is_(None)))
        ).all()
        workers = (
            await session.exec(select(Worker).where(Worker.deleted_at.is_(None)))
        ).all()
        models = (
            await session.exec(select(Model).where(Model.deleted_at.is_(None)))
        ).all()
        model_instances = (
            await session.exec(
                select(ModelInstance).where(ModelInstance.deleted_at.is_(None))
            )
        ).all()
        model_routes = (
            (
                await session.exec(
                    select(ModelRoute).where(ModelRoute.deleted_at.is_(None))
                )
            ).all()
            if include_routes
            else []
        )
        route_targets = (
            (await session.exec(select(ModelRouteTarget))).all()
            if include_routes
            else []
        )
        gpu_instances = (
            (
                await session.exec(
                    select(GPUInstance).where(GPUInstance.deleted_at.is_(None))
                )
            ).all()
            if include_gpu_instances
            else []
        )
    else:
        org_id = ctx.current_principal_id
        user_pid = getattr(ctx, "user_principal_id", None) or getattr(
            ctx.user, "principal_id", 0
        )
        group_pids = list(getattr(ctx, "group_principal_ids", None) or [])
        accessible_ids, _ = await _accessible_clusters(
            session, user_pid, org_id, group_pids
        )
        clusters = (
            await session.exec(
                select(Cluster).where(
                    Cluster.deleted_at.is_(None),
                    (Cluster.owner_principal_id == org_id)
                    | (Cluster.id.in_(accessible_ids or {-1})),
                )
            )
        ).all()
        visible_cids = {c.id for c in clusters if c.id is not None}
        workers = (
            (
                await session.exec(
                    select(Worker).where(
                        Worker.deleted_at.is_(None),
                        Worker.cluster_id.in_(visible_cids),
                    )
                )
            ).all()
            if visible_cids
            else []
        )
        models = (
            await session.exec(
                select(Model).where(
                    Model.deleted_at.is_(None),
                    Model.owner_principal_id == org_id,
                )
            )
        ).all()
        model_instances = (
            await session.exec(
                select(ModelInstance).where(
                    ModelInstance.deleted_at.is_(None),
                    ModelInstance.owner_principal_id == org_id,
                )
            )
        ).all()
        model_routes = (
            (
                await session.exec(
                    select(ModelRoute).where(
                        ModelRoute.deleted_at.is_(None),
                        ModelRoute.owner_principal_id == org_id,
                    )
                )
            ).all()
            if include_routes
            else []
        )
        route_ids = {r.id for r in model_routes if r.id is not None}
        route_targets = (
            (
                await session.exec(
                    select(ModelRouteTarget).where(
                        ModelRouteTarget.route_id.in_(route_ids)
                    )
                )
            ).all()
            if include_routes and route_ids
            else []
        )
        gpu_instances = (
            (
                await session.exec(
                    select(GPUInstance).where(
                        GPUInstance.deleted_at.is_(None),
                        GPUInstance.owner_principal_id == org_id,
                    )
                )
            ).all()
            if include_gpu_instances
            else []
        )

    return build_resource_topology_graph(
        clusters=clusters,
        workers=workers,
        model_instances=model_instances,
        models=models,
        model_routes=model_routes,
        route_targets=route_targets,
        gpu_instances=gpu_instances,
        cluster_id=cluster_id,
        model_id=model_id,
        only_anomalies=only_anomalies,
        include_routes=include_routes,
        include_gpu_instances=include_gpu_instances,
        aggregate_level=aggregate_level,
    )
