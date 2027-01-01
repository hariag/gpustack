from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from tokenflash.api.exceptions import ConflictException
from tokenflash.monitoring import host
from tokenflash.monitoring.host_thresholds import (
    HostThresholds,
    threshold_metrics,
    write_thresholds,
)

_WORKER = SimpleNamespace(id=7, cluster_id=3)
_TARGET = dict(worker_id="7", cluster_id="3", job="tokenflash-node", instance="local")
_LIMITS = HostThresholds()
_T = 100000


def _row(name, value, **labels):
    return {
        "metric": {**_TARGET, "__name__": name, **labels},
        "value": [_T, str(value)],
    }


def _series(name, **labels):
    return {
        "metric": {**_TARGET, "__name__": "tokenflash_host_" + name, **labels},
        "values": [[_T - 930, "10"], [_T - 15, "NaN"], [_T - 5, "inf"], [_T, "0"]],
    }


def _status():
    return [_row("up", 1), _row("", _T - 6, tf_sample="time")]


async def _read(monkeypatch, kind, values, history):
    monkeypatch.setattr(host, "prometheus_url", lambda: "http://prometheus")
    instant = AsyncMock(return_value=values)
    ranged = AsyncMock(return_value=history)
    monkeypatch.setattr(host, "query_instant", instant)
    monkeypatch.setattr(host, "query_range", ranged)
    result = await host.collect_host_metrics(
        _WORKER, kind, "15m", _LIMITS, False, object(), now=_T
    )
    for call in (instant, ranged):
        assert 'worker_id="7",cluster_id="3"' in call.await_args.args[2]
    return result


@pytest.mark.asyncio
async def test_cpu_preserves_zero_and_filters_non_finite_out_of_window_or_foreign(
    monkeypatch,
):
    values = _status() + [
        _row("node_cpu_info", 1, cpu="2", package="1", core="7", model_name="CPU A"),
        _row("node_cpu_info", 1, cpu="3", package="1", core="7"),
        _row("tokenflash_host_cpu_core", 0, cpu="2"),
        _row("tokenflash_host_cpu_core", "NaN", cpu="3"),
        _row("tokenflash_host_cpu_usage", 0),
        _row("tokenflash_host_cpu_usage", 90, worker_id="9"),
        _row("tokenflash_host_cpu_usage", 88, instance="elsewhere"),
        _row(
            "tokenflash_host_threshold_percent",
            85,
            resource="cpu",
            job="tokenflash-thresholds",
        ),
    ]
    result = await _read(
        monkeypatch,
        "cpu",
        values,
        [_series("cpu_usage"), _series("cpu_user", cluster_id="2")],
    )
    assert result.status == "online" and result.threshold_synced
    assert result.sampled_at == _T - 6
    item = result.items[0]
    assert item.labels == {"model": "CPU A"}
    assert item.metrics == {"physical": 1, "logical": 2, "sockets": 1, "usage": 0}
    assert item.cores == {"2": 0}
    assert item.series == {"usage": [(_T, 0)]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows,status",
    [
        ([], "unconfigured"),
        ([_row("up", 0)], "offline"),
        ([_row("up", 1), _row("", _T - 61, tf_sample="time")], "offline"),
        (_status() + [_row("up", 1, instance="second")], "ambiguous"),
        (_status(), "partial"),
    ],
)
async def test_unavailable_is_never_idle(monkeypatch, rows, status):
    s = await _read(monkeypatch, "network", rows, [])
    assert s.status == status
    assert not s.items


@pytest.mark.asyncio
async def test_network_down_not_zero_bandwidth(monkeypatch):
    values = _status() + [
        _row(
            "node_network_info",
            1,
            device="en0",
            operstate="down",
            address="aa",
            other="ignored",
        ),
        _row("node_network_up", 0, device="en0"),
        _row(
            "ALERTS",
            1,
            resource="network",
            device="en0",
            alertname="TokenFlashNetworkDown",
            severity="critical",
            alertstate="firing",
        ),
        _row(
            "ALERTS",
            1,
            worker_id="1",
            resource="network",
            alertname="other",
            alertstate="firing",
        ),
    ]
    result = await _read(monkeypatch, "network", values, [])
    assert result.status == "partial" and not result.threshold_synced
    assert result.items[0].metrics == {"network_up": 0}
    assert result.items[0].labels == {"operstate": "down", "address": "aa"}
    assert [(a.item, a.name) for a in result.alerts] == [
        ("en0", "TokenFlashNetworkDown")
    ]


@pytest.mark.asyncio
async def test_disk_rates_use_exact_major_minor_without_parent_or_duplicate_io(
    monkeypatch,
):
    vol = dict(mountpoint="/data", device="/dev/mapper/volume")
    values = _status() + [
        _row("node_filesystem_size_bytes", 100, **vol),
        _row("node_filesystem_avail_bytes", 46, **vol),
        _row("tokenflash_host_storage_usage", 50, **vol),
        _row("node_filesystem_mount_info", 1, major="253", minor="3", **vol),
        _row(
            "node_disk_info", 1, device="dm-3", major="253", minor="3", serial="secret"
        ),
        _row("tokenflash_host_disk_read", 101, device="dm-3"),
        _row("node_filesystem_size_bytes", 100, device="/dev/sda1", mountpoint="/boot"),
        _row("tokenflash_host_disk_read", 42, device="sda"),
    ]
    result = await _read(
        monkeypatch,
        "storage",
        values,
        [_series("storage_usage", **vol), _series("disk_write", device="dm-3")],
    )
    boot, data = result.items
    assert "read" not in boot.metrics
    assert data.metrics["read"] == 101 and data.labels["disk"] == "dm-3"
    assert "serial" not in data.labels
    assert data.series["write"] == [(_T, 0)]
    moved = await _read(
        monkeypatch,
        "storage",
        values,
        [_series("storage_usage", mountpoint="/data", device="/dev/old")],
    )
    assert not moved.items[1].series


@pytest.mark.parametrize(
    "values",
    [
        {"cpu": 0},
        {"storage": 101},
        {"network": True},
        {"revision": -1},
        {"unknown": 80},
    ],
)
def test_limits_are_bounded_and_strict(values):
    with pytest.raises(ValidationError):
        HostThresholds(**values)


@pytest.mark.asyncio
async def test_stale_threshold_writes_are_rejected():
    session = AsyncMock()
    session.add = Mock()
    session.execute.return_value = SimpleNamespace(rowcount=0)
    with pytest.raises(ConflictException):
        await write_thresholds(session, 7, 10, HostThresholds(revision=1))
    session.commit.assert_not_awaited()
    session.commit.side_effect = IntegrityError("already created", {}, None)
    with pytest.raises(ConflictException):
        await write_thresholds(session, 7, 10, _LIMITS)
    assert session.rollback.await_count == 2
    session.commit.side_effect = None
    saved = await write_thresholds(session, 7, 10, HostThresholds(cpu=60))
    assert saved.cpu == 60 and saved.revision == 1


@pytest.mark.asyncio
async def test_threshold_scrape_exposes_numeric_values_only():
    row = SimpleNamespace(
        key="host.thresholds.7",
        value={"cpu": 70, "storage": 90, "network": 80},
        revision=2,
        format_version=1,
        encrypted_secrets="hidden",
        updated_by=97325,
    )
    session = AsyncMock()
    session.exec.side_effect = [
        SimpleNamespace(all=lambda: [row]),
        SimpleNamespace(all=lambda: [(7, 3), (9, 3)]),
    ]
    data = (await threshold_metrics(session)).decode()
    assert 'cluster_id="3",resource="cpu",worker_id="7"} 70.0' in data
    assert 'resource="cpu",worker_id="9"} 85.0' in data
    assert "97325" not in data and "hidden" not in data
