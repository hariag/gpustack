"""Resolve a reviewed BW150 pair from current, persisted scheduler reservations.

Internal pre-launch check only. This does not create reservations, authorize
public deployment, or replace a Worker-side launch-generation fence.
"""

from datetime import datetime
from gpustack.api.exceptions import ConflictException
from gpustack.schemas.deeplink import DeepLinkBW150LocalPD, DeepLinkBW150LocalStagedLab
from gpustack.schemas.deeplink_local_launch import (
    BW150ScheduledPair,
    BW150LocalRuntimeArtifact,
)
from gpustack.schemas.models import Model, ModelInstance, ModelInstanceStateEnum
from gpustack.schemas.deeplink_staged_host import BW150StagedScheduledPair
from gpustack.schemas.workers import Worker
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from gpustack.server.pd.deeplink_native_binding import (
    resolve_native_bw150_role_pair,
    resolve_staged_bw150_role_pair,
)
from gpustack.server.pd.runtime import bound_member_may_launch, load_pd_execution_model
from gpustack.utils.model_instance_workers import (
    get_model_instance_workloads,
    model_instance_legacy_stop,
)


async def resolve_native_bw150_scheduled_pair(
    session,
    *,
    model_id: int,
    worker_id: int,
    prefill_instance_id: int,
    decode_instance_id: int,
    reviewed_artifacts: tuple[BW150LocalRuntimeArtifact, ...],
    minimum_vram_bytes: tuple[int, int],
    now: datetime | None = None,
    expected_worker_system_principal_id: int | None = None,
) -> BW150ScheduledPair:
    """Read Worker then member locks in the scheduler's existing lock order.

    The caller is internal; minimum_vram_bytes must be supplied by the reviewed
    engine configuration, not by the model author. Returning this private proof
    does NOT transfer the reservation, register a workload, or constitute a
    lease after the transaction ends.
    """
    if len(minimum_vram_bytes) != 2 or any(
        type(value) is not int or value <= 0 for value in minimum_vram_bytes
    ):
        raise DeepLinkArtifactMismatch("invalid native reservation inputs")
    model, rows, revision_id, execution_model, indexes = await _read_bw150_reservations(
        session,
        model_id=model_id,
        worker_id=worker_id,
        prefill_instance_id=prefill_instance_id,
        decode_instance_id=decode_instance_id,
        expected_worker_system_principal_id=expected_worker_system_principal_id,
    )
    profile = getattr(execution_model.disaggregation, "deeplink_staged_profile", None)
    if not isinstance(profile, DeepLinkBW150LocalPD):
        raise DeepLinkArtifactMismatch("native bound execution profile unavailable")
    for identity, index, minimum in zip(
        (prefill_instance_id, decode_instance_id), indexes, minimum_vram_bytes
    ):
        if rows[identity].computed_resource_claim.vram[index] < minimum:
            raise DeepLinkArtifactMismatch("native reservation VRAM claim insufficient")
    pair = await resolve_native_bw150_role_pair(
        session,
        profile,
        worker_id=worker_id,
        cluster_id=model.cluster_id,
        owner_principal_id=model.owner_principal_id,
        prefill_index=indexes[0],
        decode_index=indexes[1],
        reviewed_artifacts=reviewed_artifacts,
        now=now,
    )
    for identity, index, bound in zip(
        (prefill_instance_id, decode_instance_id), indexes, (pair.prefill, pair.decode)
    ):
        if (
            rows[identity].computed_resource_claim.vram[index]
            > bound.device.memory_bytes
        ):
            raise DeepLinkArtifactMismatch("native reservation exceeds physical memory")
    return BW150ScheduledPair(
        model_id=model.id,
        revision_id=revision_id,
        execution_id=model.pd_revision_state.execution_id,
        prefill_instance_id=prefill_instance_id,
        decode_instance_id=decode_instance_id,
        pair=pair,
    )


async def _read_bw150_reservations(
    session,
    *,
    model_id,
    worker_id,
    prefill_instance_id,
    decode_instance_id,
    expected_worker_system_principal_id,
):
    # Shared authoritative reservation checks; lock Worker first, then IDs in order.
    if prefill_instance_id == decode_instance_id:
        raise DeepLinkArtifactMismatch("invalid native reservation inputs")
    worker = await Worker.one_by_id(session, worker_id, for_update=True, refresh=True)
    if worker is None or (
        expected_worker_system_principal_id is not None
        and worker.system_principal_id != expected_worker_system_principal_id
    ):
        raise DeepLinkArtifactMismatch("native reservation worker unavailable")
    rows = {}
    for identity in sorted((prefill_instance_id, decode_instance_id)):
        row = await ModelInstance.one_by_id(
            session, identity, for_update=True, refresh=True
        )
        if row is None:
            raise DeepLinkArtifactMismatch("native reservation member unavailable")
        rows[identity] = row
    model = await Model.one_by_id(session, model_id, refresh=True)
    if (
        model is None
        or model.deleted_at is not None
        or model.cluster_id is None
        or model.owner_principal_id is None
    ):
        raise DeepLinkArtifactMismatch("native model or profile unavailable")
    indexes = []
    for role, identity in zip(
        ("prefill", "decode"),
        (prefill_instance_id, decode_instance_id),
    ):
        row = rows[identity]
        if (
            row.deleted_at is not None
            or row.model_id != model.id
            or row.owner_principal_id != model.owner_principal_id
            or row.cluster_id != model.cluster_id
            or row.worker_id != worker_id
            or row.role != role
            or row.state != ModelInstanceStateEnum.SCHEDULED
            or row.spans_workers
            or model_instance_legacy_stop(row) is not None
            or get_model_instance_workloads(row)
            or not bound_member_may_launch(model, row)
            or len(row.gpu_indexes or []) != 1
        ):
            raise DeepLinkArtifactMismatch("native reservation member not launchable")
        index = row.gpu_indexes[0]
        vram = getattr(row.computed_resource_claim, "vram", None)
        if (
            type(index) is not int
            or index < 0
            or not vram
            or set(vram) != {index}
            or type(vram[index]) is not int
            or vram[index] <= 0
        ):
            raise DeepLinkArtifactMismatch("native reservation VRAM claim insufficient")
        indexes.append(index)
    revision_id = rows[prefill_instance_id].pd_revision_id
    try:
        execution_model = await load_pd_execution_model(session, model, revision_id)
    except ConflictException as exc:
        raise DeepLinkArtifactMismatch(
            "native bound execution revision unavailable"
        ) from exc
    engines = [
        role
        for role in execution_model.roles or []
        if role.name in ("prefill", "decode")
    ]
    if (
        len(engines) != 2
        or {role.name for role in engines} != {"prefill", "decode"}
        or any(role.replicas != 1 for role in engines)
    ):
        raise DeepLinkArtifactMismatch("native review supports exactly one P and one D")
    return model, rows, revision_id, execution_model, indexes


async def resolve_staged_bw150_scheduled_pair(
    session,
    *,
    model_id: int,
    worker_id: int,
    prefill_instance_id: int,
    decode_instance_id: int,
    now: datetime | None = None,
    expected_worker_system_principal_id: int | None = None,
) -> BW150StagedScheduledPair:
    # Never take minimum VRAM or artifact input from the model author.
    model, rows, revision_id, execution_model, indexes = await _read_bw150_reservations(
        session,
        model_id=model_id,
        worker_id=worker_id,
        prefill_instance_id=prefill_instance_id,
        decode_instance_id=decode_instance_id,
        expected_worker_system_principal_id=expected_worker_system_principal_id,
    )
    profile = getattr(execution_model.disaggregation, "deeplink_staged_profile", None)
    if (
        not isinstance(profile, DeepLinkBW150LocalStagedLab)
        or str(getattr(execution_model.disaggregation, "mode", None)) != "custom"
    ):
        raise DeepLinkArtifactMismatch(
            "staged bound execution must use dedicated custom transport"
        )
    pair = await resolve_staged_bw150_role_pair(
        session,
        profile,
        worker_id=worker_id,
        cluster_id=model.cluster_id,
        owner_principal_id=model.owner_principal_id,
        prefill_index=indexes[0],
        decode_index=indexes[1],
        now=now,
    )
    for identity, index, bound in zip(
        (prefill_instance_id, decode_instance_id), indexes, (pair.prefill, pair.decode)
    ):
        claim = rows[identity].computed_resource_claim.vram[index]
        if not bound.minimum_vram_bytes <= claim <= bound.device.memory_bytes:
            raise DeepLinkArtifactMismatch(
                "staged reservation VRAM claim outside review"
            )
    return BW150StagedScheduledPair(
        model_id=model.id,
        revision_id=revision_id,
        execution_id=model.pd_revision_state.execution_id,
        prefill_instance_id=prefill_instance_id,
        decode_instance_id=decode_instance_id,
        pair=pair,
    )
