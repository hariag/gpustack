"""Review-only native BW150 inventory and authenticated status receipt."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError
from gpustack_runtime.detector import ManufacturerEnum

from gpustack.api.exceptions import ForbiddenException
from gpustack.detectors.runtime import runtime as runtime_module
from gpustack.detectors.runtime.runtime import Runtime
from gpustack.routes import workers as workers_route
from gpustack.schemas.deeplink_inventory import NativeBW150Inventory
from gpustack.schemas.workers import (
    GPUDeviceStatus,
    MemoryInfo,
    WorkerStatus,
    WorkerStatusStored,
)
from gpustack.server.worker_status_buffer import (
    worker_status_flush_buffer,
    worker_status_flush_buffer_lock,
    heartbeat_flush_buffer,
    heartbeat_flush_buffer_lock,
)
from gpustack.worker.collector import WorkerStatusCollector


def device(ordinal=0, **changes):
    fields = dict(
        vendor="hygon",
        type="dtk",
        name="BW150",
        index=ordinal,
        uuid=f"GPU-{ordinal + 1:x}",
        device_index=ordinal + 3,
        device_chip_index=0,
        memory=MemoryInfo(total=65520 * (1 << 20)),
    )
    pci_bdf = changes.pop("pci_bdf", f"0000:{ordinal + 1:02x}:00.0")
    fields.update(changes)
    result = GPUDeviceStatus(**fields)
    result._native_pci_bdf = pci_bdf
    return result


def collector(native=True, configured=None):
    c = WorkerStatusCollector.__new__(WorkerStatusCollector)
    c._gpu_devices = configured
    c._native_inventory_incarnation = uuid4()
    c._detector_factory = SimpleNamespace(
        gpu_detectors=[Runtime()] if native else [SimpleNamespace()]
    )
    return c


def sample():
    c = collector()
    s = WorkerStatus(gpu_devices=[device(), device(1)])
    result = c._native_bw150_inventory(s, False)
    assert result is not None
    return result


def test_detector_preserves_hygon_pci_bdf(monkeypatch):
    gpu = SimpleNamespace(
        manufacturer=ManufacturerEnum.HYGON,
        index=1,
        name="BW150",
        uuid="GPU-2",
        driver_version=None,
        runtime_version=None,
        compute_capability=None,
        cores=None,
        cores_utilization=None,
        memory=65520,
        memory_used=0,
        memory_utilization=0,
        temperature=None,
        power=None,
        power_used=None,
        appendix={"bdf": "0000:10:00.0", "card_id": 2},
    )
    monkeypatch.setattr(runtime_module, "detect_devices", lambda **kwargs: [gpu])
    monkeypatch.setattr(runtime_module, "_mig_devices_addressable", lambda: False)
    detected = Runtime().gather_gpu_info()[0]
    assert detected._native_pci_bdf == "0000:10:00.0"
    assert "pci_bdf" not in detected.model_dump()
    assert (
        GPUDeviceStatus.model_validate(
            {**detected.model_dump(), "pci_bdf": "0000:10:00.0"}
        )._native_pci_bdf
        is None
    )
    assert detected.uuid == "GPU-2" and detected.device_index == 2


def test_two_native_devices_and_process_incarnation():
    c = collector()
    s = WorkerStatus(gpu_devices=[device(), device(1)])
    a = c._native_bw150_inventory(s, False)
    b = c._native_bw150_inventory(s, False)
    assert a.process_incarnation == b.process_incarnation
    assert [x.gpu_index for x in a.devices] == [0, 1]
    assert a.worker_id is None and a.server_received_at is None
    assert (
        collector()._native_bw150_inventory(s, False).process_incarnation
        != a.process_incarnation
    )


@pytest.mark.parametrize(
    "change",
    [
        {"name": "BW100"},
        {"pci_bdf": None},
        {"pci_bdf": "bad-bdf"},
        {"uuid": None},
        {"uuid": "GPU-0"},
        {"index": None},
        {"uuid": "GPU-1"},
        {"pci_bdf": "0000:01:00.0"},
        {"index": 0},
        {"memory": MemoryInfo(total=0)},
        {"device_index": 3},
        {"type": "cuda"},
    ],
)
def test_incorrect_or_ambiguous_native_inventory_omitted(change):
    s = WorkerStatus(gpu_devices=[device(), device(1, **change)])
    assert collector()._native_bw150_inventory(s, False) is None


def test_custom_initial_and_non_native_never_publish():
    s = WorkerStatus(gpu_devices=[device(), device(1)])
    assert collector(native=False)._native_bw150_inventory(s, False) is None
    assert collector(configured=[device()])._native_bw150_inventory(s, False) is None
    assert collector()._native_bw150_inventory(s, True) is None
    assert collector()._native_bw150_inventory(WorkerStatus(), False) is None


def test_invalid_inventory_duplicates_are_schema_rejected():
    report = sample()
    with pytest.raises(ValidationError):
        NativeBW150Inventory.model_validate(
            dict(report.model_dump(), devices=[report.devices[0], report.devices[0]])
        )


def user():
    return SimpleNamespace(
        worker=SimpleNamespace(id=73, worker_uuid="server-assigned-worker")
    )


def status(report):
    return WorkerStatusStored(
        hostname="worker",
        ip="10.0.0.1",
        ifname="eth0",
        port=10150,
        worker_uuid="forged-outer-uuid",
        status=WorkerStatus(native_bw150_inventory=report),
    )


@pytest.mark.asyncio
async def test_status_uses_authenticated_worker_and_server_receipt():
    past = datetime.now(timezone.utc) - timedelta(days=1)
    report = sample().model_copy(
        update={
            "worker_id": 999,
            "worker_uuid": "victim",
            "server_received_at": past,
        }
    )
    start = datetime.now(timezone.utc)
    request = status(report)
    request.status.native_inventory_received_at = past
    result = await workers_route.create_worker_status(user(), request)
    assert result.status_code == 204
    async with worker_status_flush_buffer_lock:
        packet = worker_status_flush_buffer.pop(73)
    assert "worker_uuid" not in packet
    # Without a current server-issued capability even a well-formed native
    # report cannot create evidence. Legacy status remains accepted.
    assert packet["status"].native_bw150_inventory is None
    assert (
        start
        <= packet["status"].native_inventory_received_at
        <= datetime.now(timezone.utc)
    )
    assert report.worker_id == 999


@pytest.mark.asyncio
async def test_heartbeat_cannot_freshen_native_receipt_and_old_worker_clears_it():
    await workers_route.create_worker_status(user(), status(sample()))
    try:
        async with worker_status_flush_buffer_lock:
            before = worker_status_flush_buffer[73][
                "status"
            ].native_inventory_received_at
        await workers_route.heartbeat(user())
        async with worker_status_flush_buffer_lock:
            after = worker_status_flush_buffer[73][
                "status"
            ].native_inventory_received_at
        assert before == after
        await workers_route.create_worker_status(user(), status(None))
        async with worker_status_flush_buffer_lock:
            assert (
                worker_status_flush_buffer[73]["status"].native_bw150_inventory is None
            )
    finally:
        async with worker_status_flush_buffer_lock:
            worker_status_flush_buffer.pop(73, None)
        async with heartbeat_flush_buffer_lock:
            heartbeat_flush_buffer.discard(73)


@pytest.mark.asyncio
async def test_no_worker_principal_cannot_report():
    with pytest.raises(ForbiddenException):
        await workers_route.create_worker_status(
            SimpleNamespace(worker=None), status(sample())
        )


def test_registration_cannot_submit_review_receipt():
    registration = SimpleNamespace(
        status=WorkerStatus(
            native_bw150_inventory=sample(),
            native_inventory_received_at=datetime.now(timezone.utc),
        )
    )
    workers_route._clear_native_inventory_on_registration(registration)
    assert registration.status.native_bw150_inventory is None
    assert registration.status.native_inventory_received_at is None


@pytest.mark.asyncio
@pytest.mark.parametrize("delta", [timedelta(minutes=-6), timedelta(seconds=31)])
async def test_stale_or_future_native_measurement_does_not_get_current_receipt(delta):
    report = sample().model_copy(
        update={"collected_at": datetime.now(timezone.utc) + delta}
    )
    await workers_route.create_worker_status(user(), status(report))
    async with worker_status_flush_buffer_lock:
        packet = worker_status_flush_buffer.pop(73)
    assert packet["status"].native_bw150_inventory is None
    assert packet["status"].native_inventory_received_at is not None


def test_status_order_cannot_restore_removed_inventory():
    from gpustack.server.worker_status_buffer import _stale_native_inventory_status

    now = datetime.now(timezone.utc)
    older = WorkerStatus(
        native_bw150_inventory=sample(),
        native_inventory_received_at=now - timedelta(seconds=3),
    )
    cleared = WorkerStatus(native_inventory_received_at=now)
    assert _stale_native_inventory_status(older, cleared)
    assert not _stale_native_inventory_status(cleared, older)
    assert not _stale_native_inventory_status(
        WorkerStatus(native_inventory_received_at=now - timedelta(seconds=3)), cleared
    )


@pytest.mark.asyncio
async def test_flush_older_packet_cannot_restore_removed_inventory(monkeypatch):
    from contextlib import asynccontextmanager
    from unittest.mock import AsyncMock
    from gpustack.server import worker_status_buffer as buffer
    from gpustack.schemas.workers import Worker
    from gpustack.server.services import WorkerService

    now = datetime.now(timezone.utc)
    current = WorkerStatus(native_inventory_received_at=now)
    older = WorkerStatus(
        native_bw150_inventory=sample(),
        native_inventory_received_at=now - timedelta(seconds=3),
    )
    worker = SimpleNamespace(
        id=73,
        deleted_at=None,
        status=current,
        state="not_ready",
        state_message=None,
        unreachable=False,
        maintenance=None,
        compute_state=lambda: None,
    )

    @asynccontextmanager
    async def fake_session():
        yield SimpleNamespace()

    monkeypatch.setattr(buffer, "async_session", fake_session)
    monkeypatch.setattr(buffer, "active_generation_ids", AsyncMock(return_value=set()))
    monkeypatch.setattr(Worker, "all_by_ids", AsyncMock(return_value=[worker]))
    persist = AsyncMock()
    monkeypatch.setattr(WorkerService, "batch_update", persist)
    async with worker_status_flush_buffer_lock:
        worker_status_flush_buffer[73] = {"status": older}
    await buffer.flush_worker_status()
    assert worker.status is current
    assert worker.status.native_bw150_inventory is None
    persist.assert_awaited_once()
