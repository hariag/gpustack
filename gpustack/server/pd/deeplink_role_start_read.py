"""Internal locked read for native role inputs; not an execution lease."""

from pathlib import PurePosixPath

from gpustack.api.exceptions import ConflictException
from gpustack.schemas.deeplink import DeepLinkBW150LocalPD, DeepLinkBW150LocalStagedLab
from gpustack.schemas.deeplink_local_launch import (
    BW150RolePreparationV1,
    BW150RoleStart,
    BW150RoleStartV1,
)
from gpustack.schemas.deeplink_staged_host import (
    BW150StagedRolePreparationV1,
    BW150StagedRoleStartV1,
    BW150StagedScheduledPair,
)
from gpustack.schemas.models import (
    Model,
    ModelInstance,
    ModelInstanceStateEnum as State,
)
from gpustack.schemas.workers import Worker
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    profile_digest,
)
from gpustack.server.pd.deeplink_native_binding import (
    resolve_native_bw150_role_pair,
    resolve_staged_bw150_role_pair,
)
from gpustack.server.pd.deeplink_review_policy import get_bw150_review_policy
from gpustack.server.pd.deeplink_role_start import (
    resolve_native_bw150_role_start,
    validate_native_bw150_role_placement,
    validate_staged_bw150_role_placement,
    resolve_staged_bw150_role_ports,
)
from gpustack.server.pd.runtime import load_pd_execution_model


async def _current_execution(session, model, member, *, staged=False):
    if member.pd_revision_id is None:
        raise DeepLinkArtifactMismatch("missing native execution revision")
    try:
        execution = await load_pd_execution_model(session, model, member.pd_revision_id)
    except ConflictException as exc:
        raise DeepLinkArtifactMismatch("native execution revision unavailable") from exc
    profile = getattr(execution.disaggregation, "deeplink_staged_profile", None)
    engines = [r for r in execution.roles or [] if r.name in ("prefill", "decode")]
    if (
        not isinstance(
            profile, DeepLinkBW150LocalStagedLab if staged else DeepLinkBW150LocalPD
        )
        or (staged and str(getattr(execution.disaggregation, "mode", None)) != "custom")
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


async def _read_role_context(
    session,
    *,
    worker_id: int,
    worker_system_principal_id: int,
    instance_id: int,
    peer_id: int,
    expected_restart_count: int,
):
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
    return model, member, peer


async def _read_role_placement(session, **assignment):
    model, member, peer = await _read_role_context(session, **assignment)
    worker_id = assignment["worker_id"]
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
    return model, member, peer, current


async def read_native_bw150_role_start(session, **assignment) -> BW150RoleStart:
    model, member, peer, current = await _read_role_placement(session, **assignment)
    return resolve_native_bw150_role_start(
        model, member, peer, current, role=member.role
    )


async def read_native_bw150_role_preparation(
    session, **assignment
) -> BW150RolePreparationV1:
    model, member, peer, current = await _read_role_placement(session, **assignment)
    proof = validate_native_bw150_role_placement(
        model, member, peer, current, role=member.role, state=State.SCHEDULED
    )
    return BW150RolePreparationV1(
        model_id=proof.model_id,
        model_instance_id=member.id,
        revision_id=proof.revision_id,
        execution_id=proof.execution_id,
        restart_count=member.restart_count or 0,
        role=member.role,
    )


async def read_native_bw150_role_start_v1(session, **assignment) -> BW150RoleStartV1:
    model, member, peer, current = await _read_role_placement(session, **assignment)
    start = resolve_native_bw150_role_start(
        model, member, peer, current, role=member.role
    )
    resolved_path = member.resolved_path
    if not resolved_path or chr(0) in resolved_path:
        raise DeepLinkArtifactMismatch("native model files not resolved")
    path = PurePosixPath(resolved_path)
    if not path.is_absolute() or not path.name:
        raise DeepLinkArtifactMismatch("native model files not resolved")
    if ".." in path.parts:
        raise DeepLinkArtifactMismatch("native model path is not canonical")
    return BW150RoleStartV1(
        inputs=start,
        restart_count=member.restart_count or 0,
        resolved_model_path=resolved_path,
    )


async def _read_staged_role_placement(session, **assignment):
    model, member, peer = await _read_role_context(session, **assignment)
    worker_id = assignment["worker_id"]
    profile = await _current_execution(session, model, member, staged=True)
    roles = {row.role: row for row in (member, peer)}
    # Minima are embedded in the current server-managed staged policy, not
    # supplied by the caller; placement validation checks them after binding.
    current = await resolve_staged_bw150_role_pair(
        session,
        profile,
        worker_id=worker_id,
        cluster_id=model.cluster_id,
        owner_principal_id=model.owner_principal_id,
        prefill_index=_current_index(roles["prefill"], 1),
        decode_index=_current_index(roles["decode"], 1),
    )
    return model, member, peer, profile, current


async def read_staged_bw150_role_preparation(
    session, **assignment
) -> BW150StagedRolePreparationV1:
    model, member, peer, profile, current = await _read_staged_role_placement(
        session, **assignment
    )
    proof = validate_staged_bw150_role_placement(
        model,
        member,
        peer,
        current,
        profile=profile,
        role=member.role,
        state=State.SCHEDULED,
    )
    if member.port or member.ports or member.named_ports:
        raise DeepLinkArtifactMismatch(
            "staged preparation has unexpected existing ports"
        )
    return BW150StagedRolePreparationV1(
        model_id=proof.model_id,
        model_instance_id=member.id,
        revision_id=proof.revision_id,
        execution_id=proof.execution_id,
        restart_count=member.restart_count or 0,
        role=member.role,
        transport="dlslime-staged-host",
    )


async def read_staged_bw150_role_start_v1(
    session, **assignment
) -> BW150StagedRoleStartV1:
    model, member, peer, profile, current = await _read_staged_role_placement(
        session, **assignment
    )
    proof = validate_staged_bw150_role_placement(
        model,
        member,
        peer,
        current,
        profile=profile,
        role=member.role,
        state=State.STARTING,
    )
    ports = resolve_staged_bw150_role_ports(member, peer)
    resolved_path = member.resolved_path
    if not resolved_path or chr(0) in resolved_path:
        raise DeepLinkArtifactMismatch("staged model files not resolved")
    path = PurePosixPath(resolved_path)
    if (
        not path.is_absolute()
        or not path.name
        or ".." in path.parts
        or str(path) != resolved_path
    ):
        raise DeepLinkArtifactMismatch("staged model path is not canonical")
    return BW150StagedRoleStartV1(
        model_id=proof.model_id,
        revision_id=proof.revision_id,
        execution_id=proof.execution_id,
        model_instance_id=member.id,
        restart_count=member.restart_count or 0,
        role_binding=getattr(current, member.role),
        ports=ports,
        resolved_model_path=resolved_path,
        accelerator="BW150",
        runtime="dcu",
        transport="dlslime-staged-host",
    )


async def read_staged_bw150_active_proof(
    session,
    *,
    expected_api_port: int,
    **assignment,
) -> BW150StagedScheduledPair:
    model, member, peer, profile, current = await _read_staged_role_placement(
        session, **assignment
    )
    if member.state not in (State.STARTING, State.RUNNING):
        raise DeepLinkArtifactMismatch("staged role is not active")
    proof = validate_staged_bw150_role_placement(
        model,
        member,
        peer,
        current,
        profile=profile,
        role=member.role,
        state=member.state,
    )
    ports = resolve_staged_bw150_role_ports(member, peer)
    if type(expected_api_port) is not int or ports.api != expected_api_port:
        raise DeepLinkArtifactMismatch("staged active API port changed")
    return proof
