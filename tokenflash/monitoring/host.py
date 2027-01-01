"""Worker-scoped host inventory, rates and alerts from the node exporter.

Only fixed metric names and worker IDs resolved by the permission check enter
PromQL. Return an explicit availability state when telemetry is missing. A
disconnected collector must never turn into an idle machine in the UI.
"""

import asyncio
import math
import time
from collections import defaultdict
from typing import Literal, Optional

import aiohttp
from pydantic import BaseModel, Field

from tokenflash.monitoring.host_thresholds import HostThresholds
from tokenflash.monitoring.prometheus import (
    instant_value,
    parse_window,
    prometheus_url,
    query_instant,
    query_range,
)

HostKind = Literal["cpu", "network", "storage"]
HostWindow = Literal["15m", "1h", "6h", "24h", "7d"]
_PREFIX = "tokenflash_host_"
_NODE = "tokenflash-node"
_THRESHOLDS = "tokenflash-thresholds"
_SERIES = {
    "cpu": ("cpu_usage", "cpu_user", "cpu_system", "cpu_iowait"),
    "network": tuple(
        "network_" + direction + suffix
        for direction in ("rx", "tx")
        for suffix in ("", "_errors", "_drops", "_packets")
    )
    + ("network_usage",),
    "storage": (
        "storage_usage",
        "storage_inodes",
        "disk_read",
        "disk_write",
        "disk_reads",
        "disk_writes",
        "disk_busy",
    ),
}
_INVENTORY = {
    "cpu": (
        "node_cpu_info",
        "node_load1",
        "node_load5",
        "node_load15",
        "node_memory_MemTotal_bytes",
        "node_memory_MemAvailable_bytes",
        "node_procs_running",
        "node_procs_blocked",
        _PREFIX + "cpu_core",
    ),
    "network": (
        "node_network_info",
        "node_network_up",
        "node_network_mtu_bytes",
        "node_network_speed_bytes",
    ),
    "storage": (
        "node_filesystem_size_bytes",
        "node_filesystem_free_bytes",
        "node_filesystem_avail_bytes",
        "node_filesystem_readonly",
        "node_filesystem_mount_info",
        "node_filesystem_files",
        "node_filesystem_files_free",
        "node_disk_info",
    ),
}


class HostItem(BaseModel):
    key: str
    labels: dict[str, str] = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)
    series: dict[str, list[tuple[int, float]]] = Field(default_factory=dict)
    cores: dict[str, float] = Field(default_factory=dict)


class HostAlert(BaseModel):
    name: str
    state: Literal["pending", "firing"]
    severity: Literal["warning", "critical"]
    item: Optional[str] = None


class ActiveHostAlert(HostAlert):
    worker_id: int
    worker_name: str
    resource: Literal["host", "cpu", "network", "storage"]


class ActiveHostAlerts(BaseModel):
    status: Literal["online", "unavailable", "unconfigured", "partial", "empty"]
    total: int = 0
    items: list[ActiveHostAlert] = Field(default_factory=list)


_RULES = {
    "TokenFlashCPUHigh": "cpu",
    "TokenFlashNetworkHigh": "network",
    "TokenFlashStorageHigh": "storage",
    "TokenFlashHostDown": "host",
    "TokenFlashNetworkDown": "network",
    "TokenFlashNetworkErrors": "network",
    "TokenFlashNetworkDrops": "network",
    "TokenFlashStorageReadOnly": "storage",
    "TokenFlashInodesHigh": "storage",
    "TokenFlashThresholdsDown": "host",
}


def _active_host_alerts(rows, workers):
    monitored = set()
    active = {}
    for row in rows:
        labels = row.get("metric") or {}
        pair = (labels.get("worker_id"), labels.get("cluster_id"))
        if pair not in workers or instant_value(row) is None:
            continue
        if labels.get("__name__") == "up" and labels.get("job") == _NODE:
            monitored.add(pair)
            continue
        name = labels.get("alertname")
        if (
            labels.get("__name__") != "ALERTS"
            or labels.get("alertstate") != "firing"
            or instant_value(row) != 1
            or name not in _RULES
            or labels.get("resource") != _RULES[name]
        ):
            continue
        worker_id, worker_name = workers[pair]
        item = labels.get("mountpoint") or labels.get("device")
        active[(worker_id, name, item)] = ActiveHostAlert(
            worker_id=worker_id,
            worker_name=worker_name,
            resource=_RULES[name],
            name=name,
            state="firing",
            item=item,
            severity="critical" if labels.get("severity") == "critical" else "warning",
        )
    items = sorted(
        active.values(), key=lambda a: (a.severity, a.worker_id, a.name, a.item or "")
    )
    return ActiveHostAlerts(
        status=(
            "online"
            if len(monitored) == len(workers)
            else "partial" if monitored or items else "unconfigured"
        ),
        total=len(items),
        items=items[:100],
    )


async def collect_active_host_alerts(visible, client):
    """One bounded query per refresh. No device, IP or owner data from unowned workers."""
    workers = {
        (str(wid), str(cluster)): (wid, name)
        for wid, name, cluster in visible
        if cluster is not None
    }
    if not workers:
        return ActiveHostAlerts(status="empty")
    base = prometheus_url()
    if not base or client is None:
        return ActiveHostAlerts(status="unconfigured")
    # These ids come exclusively from the authorized inventory. Verify the
    # worker/cluster pair again before projecting an allowlisted rule.
    ids = "|".join(str(int(wid)) for wid, _ in workers)
    scope = f'worker_id=~"{ids}"'
    expr = (
        f'ALERTS{{{scope},alertname=~"TokenFlash.+",alertstate="firing",'
        'resource=~"host|cpu|network|storage"}'
        f' or up{{{scope},job="{_NODE}"}}'
    )
    try:
        rows = await query_instant(client, base, expr, int(time.time()))
    except (ValueError, aiohttp.ClientError, OSError):
        return ActiveHostAlerts(status="unavailable")
    return _active_host_alerts(rows, workers)


class HostSnapshot(BaseModel):
    worker_id: int
    kind: HostKind
    status: Literal[
        "unconfigured", "offline", "unavailable", "ambiguous", "partial", "online"
    ] = "unconfigured"
    start: int
    end: int
    step: int
    sampled_at: Optional[int] = None
    thresholds: HostThresholds
    threshold_synced: bool = False
    can_edit: bool
    items: list[HostItem] = Field(default_factory=list)
    alerts: list[HostAlert] = Field(default_factory=list)


def _queries(scope, kind):
    names = "|".join(_PREFIX + k for k in _SERIES[kind])
    inventory = "|".join(_INVENTORY[kind])
    node = f'job="{_NODE}",{scope}'
    now = (
        f'{{{node},__name__=~"up|{names}|{inventory}"}}'
        f' or label_replace(timestamp(up{{{node}}}),"tf_sample","time","","")'
        f' or {_PREFIX}threshold_percent{{job="{_THRESHOLDS}",{scope},resource="{kind}"}}'
        f' or ALERTS{{{scope},alertname=~"TokenFlash.+",resource=~"host|{kind}"}}'
    )
    # Exclude gaps when a host goes offline, including the final partial minute.
    history = (
        f'{{{node},__name__=~"{names}"}}'
        f' and on(instance,cluster_id,worker_id) (up{{{node}}} == 1)'
    )
    return now, history


def _scoped(rows, worker_id, cluster_id):
    for row in rows:
        labels = row.get("metric") or {}
        if (labels.get("worker_id"), labels.get("cluster_id")) == (
            str(worker_id),
            str(cluster_id),
        ):
            yield labels, row


def _metadata(result, rows):
    targets = []
    for labels, row in rows:
        name, value = labels.get("__name__"), instant_value(row)
        if value is None:
            continue
        if name == "up" and labels.get("job") == _NODE:
            targets.append((labels.get("instance"), value))
        elif labels.get("tf_sample") == "time" and labels.get("job") == _NODE:
            result.sampled_at = int(value)
        elif name == _PREFIX + "threshold_percent" and labels.get("job") == _THRESHOLDS:
            result.threshold_synced = labels.get(
                "resource"
            ) == result.kind and value == getattr(result.thresholds, result.kind)
        elif name == "ALERTS" and labels.get("resource") in ("host", result.kind):
            if labels.get("alertstate") in ("pending", "firing") and value == 1:
                result.alerts.append(
                    HostAlert(
                        name=labels.get("alertname", ""),
                        state=labels["alertstate"],
                        severity=(
                            "critical"
                            if labels.get("severity") == "critical"
                            else "warning"
                        ),
                        item=labels.get("mountpoint") or labels.get("device"),
                    )
                )
    if len(targets) > 1:
        result.status = "ambiguous"
    elif not targets:
        result.status = "unconfigured"
    elif (
        targets[0][1] != 1
        or not targets[0][0]
        or not result.sampled_at
        or (result.end - result.sampled_at > 60)
    ):
        result.status = "offline"
    else:
        return targets[0][0]
    return None


def _samples(row, start, end):
    for pair in row.get("values", []):
        try:
            ts, sample = pair
            ts, sample = int(ts), float(sample)
        except (ValueError, TypeError, OverflowError):
            continue
        if start <= ts <= end and math.isfinite(sample):
            yield ts, sample


def _device(labels):
    return labels.get("mountpoint") or labels.get("device") or ""


class _Metrics:
    def __init__(self, result, target, rows, history):
        self.values = defaultdict(dict)
        self.info = defaultdict(dict)
        self.series = defaultdict(dict)
        self.cores = {}
        self.kind = result.kind
        for labels, row in rows:
            if labels.get("job") == _NODE and labels.get("instance") == target:
                self._current(labels, row)
        for labels, row in history:
            if labels.get("job") != _NODE or labels.get("instance") != target:
                continue
            name = labels.get("__name__", "")
            if name.removeprefix(_PREFIX) not in _SERIES[result.kind]:
                continue
            key = _device(labels)
            samples = list(_samples(row, result.start, result.end))
            if samples:
                self.series[key][name.split("_", 3)[-1]] = samples
                # Record whether a mount was remapped within this interval.
                if labels.get("mountpoint"):
                    self.info["history_device"].setdefault(key, set()).add(
                        labels.get("device")
                    )

    def _current(self, labels, row):
        name = labels.get("__name__", "")
        value = instant_value(row)
        if value is None or name in ("up", "sample_time"):
            return
        key = _device(labels)
        if name == _PREFIX + "cpu_core":
            if labels.get("cpu", "").isdigit():
                self.cores[labels["cpu"]] = value
        elif name == "node_cpu_info":
            self.info[name][labels.get("cpu", "")] = labels
        elif name.startswith(_PREFIX):
            self.values[key][name.split("_", 3)[-1]] = value
        elif name in _INVENTORY[self.kind]:
            if not name.endswith("_info"):
                self.values[key][name.removeprefix("node_")] = value
            self.info[name][key] = labels

    def cpu(self):
        chips = list(self.info["node_cpu_info"].values())
        counts = {
            (c.get("package"), c.get("core"))
            for c in chips
            if c.get("package") is not None and c.get("core") is not None
        }
        values = self.values[""]
        if chips or self.cores:
            values["logical"] = len(chips) or len(self.cores)
        if counts:
            values["physical"] = len(counts)
            values["sockets"] = len({p for p, _ in counts})
        if not values and not self.cores:
            return []
        return [
            HostItem(
                key="cpu",
                labels={
                    "model": next(
                        (c["model_name"] for c in chips if c.get("model_name")), ""
                    )
                },
                metrics=values,
                cores=self.cores,
                series=self.series[""],
            )
        ]

    def network(self):
        items = []
        for key in sorted(
            set(self.info["node_network_info"]) | set(self.info["node_network_up"])
        ):
            info = self.info["node_network_info"].get(key, {})
            items.append(
                HostItem(
                    key=key,
                    labels={
                        k: info[k]
                        for k in ("address", "operstate", "duplex", "adminstate")
                        if k in info
                    },
                    metrics=self.values[key],
                    series=self.series[key],
                )
            )
        return items

    def storage(self):
        disks = {
            (v["major"], v["minor"]): k
            for k, v in self.info["node_disk_info"].items()
            if "major" in v and "minor" in v
        }
        items = []
        for mount, info in sorted(self.info["node_filesystem_size_bytes"].items()):
            device = info.get("device", "")
            meta = self.info["node_filesystem_mount_info"].get(mount, {})
            disk = disks.get((meta.get("major"), meta.get("minor")))
            labels = {"device": device, "fstype": info.get("fstype", "")}
            values, series = dict(self.values[mount]), dict(self.series[mount])
            if self.info["history_device"].get(mount, {device}) != {device}:
                series.clear()
            elif disk and meta.get("device") == device:
                labels["disk"] = disk
                values.update(self.values[disk])
                series.update(self.series[disk])
            items.append(
                HostItem(key=mount, labels=labels, metrics=values, series=series)
            )
        return items


def _complete(kind, item):
    required = {
        "cpu": ("usage", "logical"),
        "network": ("rx", "tx", "network_up"),
        "storage": ("usage", "filesystem_size_bytes", "filesystem_avail_bytes"),
    }
    return bool(item.series) and all(k in item.metrics for k in required[kind])


async def collect_host_metrics(
    worker,
    kind: HostKind,
    window: HostWindow,
    thresholds: HostThresholds,
    can_edit: bool,
    client,
    *,
    now: Optional[int] = None,
) -> HostSnapshot:
    end = int(time.time()) if now is None else now
    seconds = parse_window(window)
    result = HostSnapshot(
        worker_id=worker.id,
        kind=kind,
        start=end - seconds,
        end=end,
        step=max(15, seconds // 120),
        thresholds=thresholds,
        can_edit=can_edit,
    )
    base = prometheus_url()
    if not base or client is None or worker.cluster_id is None:
        return result
    scope = f'worker_id="{int(worker.id)}",cluster_id="{int(worker.cluster_id)}"'
    instant, history = _queries(scope, kind)
    current, ranges = await asyncio.gather(
        query_instant(client, base, instant, end),
        query_range(client, base, history, result.start, end, result.step),
        return_exceptions=True,
    )
    for query in (current, ranges):
        if isinstance(query, BaseException) and not isinstance(
            query, (ValueError, TimeoutError, aiohttp.ClientError, OSError)
        ):
            raise query
    if isinstance(current, Exception):
        result.status = "unavailable"
        return result
    rows = list(_scoped(current, worker.id, worker.cluster_id))
    target = _metadata(result, rows)
    if not target:
        return result
    history_rows = [] if isinstance(ranges, Exception) else ranges
    metrics = _Metrics(
        result, target, rows, _scoped(history_rows, worker.id, worker.cluster_id)
    )
    result.items = {
        "cpu": metrics.cpu,
        "network": metrics.network,
        "storage": metrics.storage,
    }[kind]()
    result.status = (
        "online"
        if result.items and all(_complete(kind, v) for v in result.items)
        else "partial"
    )
    return result
