"""Internal locked read for native role inputs; not an execution lease."""

from gpustack.api.exceptions import ConflictException
from gpustack.schemas.deeplink import DeepLinkBW150LocalPD
from gpustack.schemas.deeplink_local_launch import BW150RoleStart
from gpustack.schemas.models import Model, ModelInstance
from gpustack.schemas.workers import Worker
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    profile_digest,
)
from gpustack.server.pd.deeplink_native_binding import resolve_native_bw150_role_pair
from gpustack.server.pd.deeplink_review_policy import get_bw150_review_policy
from gpustack.server.pd.deeplink_role_start import resolve_native_bw150_role_start
from gpustack.server.pd.runtime import load_pd_execution_model


async def _current_execution(session, model, member):
    if member.pd_revision_id is None:
        raise DeepLinkArtifactMismatch("missing native execution revision")
    try:
        execution = await load_pd_execution_model(session, model, member.pd_revision_id)
    except ConflictException as exc:
        raise DeepLinkArtifactMismatch("native execution revision unavailable") from exc
    profile = getattr(execution.disaggregation, "deeplink_staged_profile", None)
    engines = [r for r in execution.roles or [] if r.name in ("prefill", "decode")]
    if (
        not isinstance(profile, DeepLinkBW150LocalPD)
        or len(engines) != 2
        or {r.name for r in engines} != {"prefill", "decode"}
        or any(r.replicas != 1 for r in engines)
    ):
        raise DeepLinkArtifactMismatch(
            "native execution profile does not support a pair"
        )
    return profile


def _current_index(row, minimum):
    if len(row.gpu_indexes or []) != 1 or type(row.gpu_indexes[0]) is not int:
        raise DeepLinkArtifactMismatch("native member has no single assigned device")
    index = row.gpu_indexes[0]
    claim = getattr(row.computed_resource_claim, "vram", None)
    if not claim or type(claim.get(index)) is not int or claim[index] < minimum:
        raise DeepLinkArtifactMismatch("native member claim below reviewed minimum")
    return index


async def read_native_bw150_role_start(
    session,
    *,
    worker_id: int,
    worker_system_principal_id: int,
    instance_id: int,
    peer_id: int,
    expected_restart_count: int,
) -> BW150RoleStart:
    """Read current Worker then member rows in scheduler lock order.

    The explicitly scoped IDs must come from an assigned Worker flow, not a
    public deployment request. We recheck scope on locked rows regardless.
    Caller owns the transaction; this helper never updates or commits.
    """
    if instance_id == peer_id or type(expected_restart_count) is not int:
        raise DeepLinkArtifactMismatch("invalid native start member inputs")
    worker = await Worker.one_by_id(session, worker_id, for_update=True, refresh=True)
    if (
        worker is None
        or worker.deleted_at is not None
        or worker.system_principal_id != worker_system_principal_id
    ):
        raise DeepLinkArtifactMismatch("native Worker assignment unavailable")
    rows = {}
    for id_ in sorted((instance_id, peer_id)):
        row = await ModelInstance.one_by_id(session, id_, for_update=True, refresh=True)
        if row is None or row.worker_id != worker_id:
            raise DeepLinkArtifactMismatch("native member assignment unavailable")
        rows[id_] = row
    member, peer = rows[instance_id], rows[peer_id]
    if (
        {member.role, peer.role} != {"prefill", "decode"}
        or (member.restart_count or 0) != expected_restart_count
        or member.model_id != peer.model_id
    ):
        raise DeepLinkArtifactMismatch("native member launch attempt changed")
    model = await Model.one_by_id(session, member.model_id, refresh=True)
    if model is None or model.deleted_at is not None:
        raise DeepLinkArtifactMismatch("native model unavailable")
    profile = await _current_execution(session, model, member)
    policy = get_bw150_review_policy(profile_digest(profile))
    roles = {row.role: row for row in (member, peer)}
    current = await resolve_native_bw150_role_pair(
        session,
        profile,
        worker_id=worker_id,
        cluster_id=model.cluster_id,
        owner_principal_id=model.owner_principal_id,
        prefill_index=_current_index(
            roles["prefill"], policy.prefill_minimum_vram_bytes
        ),
        decode_index=_current_index(roles["decode"], policy.decode_minimum_vram_bytes),
        reviewed_artifacts=(policy.artifact,),
    )
    return resolve_native_bw150_role_start(
        model, member, peer, current, role=member.role
    )
