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
from gpustack.schemas.deeplink_staged_host import (
    BW150StagedBoundRole,
    BW150StagedRolePair,
    DeepLinkBW150LocalStagedLab,
)
from gpustack.schemas.workers import Worker, WorkerStateEnum
from gpustack.server.deeplink_inventory_generation import generation_table
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    profile_digest,
)
from gpustack.server.pd.deeplink_review_policy import get_bw150_staged_review_policy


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
    if not isinstance(profile, DeepLinkBW150LocalPD):
        raise DeepLinkArtifactMismatch("native binding requires native profile")
    digest = profile_digest(profile)
    matches = [
        artifact
        for artifact in reviewed_artifacts
        if isinstance(artifact, BW150LocalRuntimeArtifact)
        and artifact.profile_digest == digest
        and artifact.base_manifest == profile.prefill.image
    ]
    if len(matches) != 1:
        raise DeepLinkArtifactMismatch("missing or ambiguous reviewed local artifact")
    worker, receipt, devices = await _current_bw150_inventory(
        session,
        worker_id=worker_id,
        cluster_id=cluster_id,
        owner_principal_id=owner_principal_id,
        prefill_index=prefill_index,
        decode_index=decode_index,
        now=now,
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


async def _current_bw150_inventory(
    session,
    *,
    worker_id,
    cluster_id,
    owner_principal_id,
    prefill_index,
    decode_index,
    now: datetime | None,
):
    # Shared authority check, never bypassed by a separate transport.
    now = now or datetime.now(timezone.utc)
    if now.utcoffset() is None:
        raise DeepLinkArtifactMismatch("native binding requires an aware server clock")
    if (
        type(prefill_index) is not int
        or type(decode_index) is not int
        or prefill_index < 0
        or decode_index < 0
        or prefill_index == decode_index
    ):
        raise DeepLinkArtifactMismatch("invalid or same physical index requested")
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
    return worker, receipt, devices


async def resolve_staged_bw150_role_pair(
    session,
    profile: DeepLinkBW150LocalStagedLab,
    *,
    worker_id: int,
    cluster_id: int,
    owner_principal_id: int,
    prefill_index: int,
    decode_index: int,
    now: datetime | None = None,
) -> BW150StagedRolePair:
    # Private staged binding using the same current inventory authority.
    if not isinstance(profile, DeepLinkBW150LocalStagedLab):
        raise DeepLinkArtifactMismatch("staged binding requires staged profile")
    worker, receipt, devices = await _current_bw150_inventory(
        session,
        worker_id=worker_id,
        cluster_id=cluster_id,
        owner_principal_id=owner_principal_id,
        prefill_index=prefill_index,
        decode_index=decode_index,
        now=now,
    )
    if getattr(worker, "ip", None) != "127.0.0.1":
        raise DeepLinkArtifactMismatch(
            "staged binding requires isolated loopback Worker"
        )
    policy = get_bw150_staged_review_policy(
        profile,
        worker_id=worker.id,
        worker_uuid=worker.worker_uuid,
        worker_server_generation=receipt.server_generation,
    )
    if (
        devices[prefill_index].memory_bytes < policy.prefill_minimum_vram_bytes
        or devices[decode_index].memory_bytes < policy.decode_minimum_vram_bytes
    ):
        raise DeepLinkArtifactMismatch("staged role lacks reviewed physical VRAM")
    values = dict(
        worker_id=worker.id,
        worker_uuid=worker.worker_uuid,
        server_generation=receipt.server_generation,
        server_sequence=receipt.server_sequence,
        received_at=receipt.server_received_at,
        artifact=policy.artifact,
    )
    return BW150StagedRolePair(
        prefill=BW150StagedBoundRole(
            role="prefill",
            device=devices[prefill_index],
            minimum_vram_bytes=policy.prefill_minimum_vram_bytes,
            **values,
        ),
        decode=BW150StagedBoundRole(
            role="decode",
            device=devices[decode_index],
            minimum_vram_bytes=policy.decode_minimum_vram_bytes,
            **values,
        ),
    )
