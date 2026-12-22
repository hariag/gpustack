"""Bind a lab placement to actual authenticated Worker state.

This does not allocate GPU capacity or admit a model. The caller must own
the scheduler reservation and use a server-managed reviewed allowlist.
"""

from datetime import datetime, timedelta, timezone
import sqlalchemy as sa
from gpustack.schemas.deeplink import DeepLinkBW150LocalPD
from gpustack.schemas.deeplink_local_launch import (
    BW150BoundRole,
    BW150LocalRolePair,
    BW150LocalRuntimeArtifact,
)
from gpustack.schemas.workers import Worker, WorkerStateEnum
from gpustack.server.deeplink_inventory_generation import generation_table
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    profile_digest,
)


async def resolve_native_bw150_role_pair(
    session,
    profile: DeepLinkBW150LocalPD,
    *,
    worker_id: int,
    cluster_id: int,
    owner_principal_id: int,
    prefill_index: int,
    decode_index: int,
    reviewed_artifacts: tuple[BW150LocalRuntimeArtifact, ...],
    now: datetime | None = None,
) -> BW150LocalRolePair:
    now = now or datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise DeepLinkArtifactMismatch("native binding requires an aware server clock")
    if prefill_index == decode_index:
        raise DeepLinkArtifactMismatch("same physical index requested for both roles")
    digest = profile_digest(profile)
    matches = [
        artifact
        for artifact in reviewed_artifacts
        if artifact.profile_digest == digest
        and artifact.base_manifest == profile.prefill.image
    ]
    if len(matches) != 1:
        raise DeepLinkArtifactMismatch("missing or ambiguous reviewed local artifact")
    worker = await Worker.one_by_id(session, worker_id, for_update=True, refresh=True)
    if (
        worker is None
        or worker.deleted_at is not None
        or worker.cluster_id != cluster_id
        or worker.owner_principal_id != owner_principal_id
        or worker.state != WorkerStateEnum.READY
        or not worker.worker_uuid
    ):
        raise DeepLinkArtifactMismatch("native worker unavailable or out of scope")
    status = worker.status
    receipt = status.native_bw150_inventory if status else None
    if (
        receipt is None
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
        raise DeepLinkArtifactMismatch(
            "missing, expired or invalid native worker receipt"
        )
    query = sa.select(
        generation_table.c.generation,
        generation_table.c.sequence,
        generation_table.c.process_incarnation,
    ).where(generation_table.c.worker_id == worker.id)
    current = (await session.execute(query)).mappings().one_or_none()
    if (
        current is None
        or current["generation"] != str(receipt.server_generation)
        or current["sequence"] != receipt.server_sequence
        or current["process_incarnation"] != str(receipt.process_incarnation)
    ):
        raise DeepLinkArtifactMismatch("native worker generation changed")
    if any(
        len({getattr(device, field) for device in receipt.devices})
        != len(receipt.devices)
        for field in ("gpu_uuid", "pci_bdf", "gpu_index")
    ):
        raise DeepLinkArtifactMismatch("native inventory contains ambiguous devices")
    devices = {device.gpu_index: device for device in receipt.devices}
    if (
        len(devices) != len(receipt.devices)
        or prefill_index not in devices
        or decode_index not in devices
    ):
        raise DeepLinkArtifactMismatch(
            "reserved device does not match native inventory"
        )
    values = dict(
        worker_id=worker.id,
        worker_uuid=worker.worker_uuid,
        server_generation=receipt.server_generation,
        server_sequence=receipt.server_sequence,
        received_at=receipt.server_received_at,
        artifact=matches[0],
    )
    return BW150LocalRolePair(
        prefill=BW150BoundRole(role="prefill", device=devices[prefill_index], **values),
        decode=BW150BoundRole(role="decode", device=devices[decode_index], **values),
    )
