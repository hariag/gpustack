"""Explicit private-loopback staged activation; public admission stays closed."""

import os
from datetime import datetime, timedelta, timezone

from gpustack.schemas.deeplink import DeepLinkBW150LocalStagedLab
from gpustack.schemas.workers import WorkerStateEnum
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from gpustack.server.pd.deeplink_review_policy import get_bw150_staged_review_policy

STAGED_ENABLE_ENV = "GPUSTACK_DEEPLINK_BW150_STAGED_ISOLATED_ENABLE"


def staged_isolated_enabled() -> bool:
    return os.environ.get(STAGED_ENABLE_ENV) == "1"


def eligible_staged_worker(worker, profile, *, now=None) -> bool:
    """Prune only; the scheduler seal still locks and revalidates DB authority."""
    if not staged_isolated_enabled() or not isinstance(
        profile, DeepLinkBW150LocalStagedLab
    ):
        return False
    now = now or datetime.now(timezone.utc)
    status = worker.status
    receipt = status.native_bw150_inventory if status else None
    if (
        worker.ip != "127.0.0.1"
        or worker.state != WorkerStateEnum.READY
        or worker.deleted_at is not None
        or not worker.worker_uuid
        or receipt is None
        or receipt.worker_id != worker.id
        or receipt.worker_uuid != worker.worker_uuid
        or receipt.server_generation is None
        or receipt.server_sequence is None
        or receipt.server_received_at is None
        or status.native_inventory_received_at != receipt.server_received_at
        or not timedelta(0) <= now - receipt.server_received_at <= timedelta(minutes=5)
        or not timedelta(seconds=-30)
        <= now - receipt.collected_at
        <= timedelta(minutes=5)
    ):
        return False
    devices = status.gpu_devices or []
    if len(devices) < 2 or any(
        d.vendor != "hygon" or d.name != "BW150" or d.type != "dtk" for d in devices
    ):
        return False
    observed = {(d.index, d.uuid, d.device_index) for d in devices}
    attested = {(d.gpu_index, d.gpu_uuid, d.device_index) for d in receipt.devices}
    if (
        len(observed) != len(devices)
        or observed != attested
        or len(attested) != len(receipt.devices)
    ):
        return False
    try:
        policy = get_bw150_staged_review_policy(
            profile,
            worker_id=worker.id,
            worker_uuid=worker.worker_uuid,
            worker_server_generation=receipt.server_generation,
        )
    except DeepLinkArtifactMismatch:
        return False
    return any(
        a.gpu_index != b.gpu_index
        and a.memory_bytes >= policy.prefill_minimum_vram_bytes
        and b.memory_bytes >= policy.decode_minimum_vram_bytes
        for a in receipt.devices
        for b in receipt.devices
    )
