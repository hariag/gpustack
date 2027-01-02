"""Read prepared BW150 role inputs without granting launch authority."""

from typing import Literal

from pydantic import ValidationError

from gpustack.schemas.deeplink import DeepLinkBW150LocalPD, DeepLinkBW150LocalStagedLab
from gpustack.schemas.deeplink_local_launch import (
    BW150LocalRolePair,
    BW150RoleStart,
    BW150ScheduledPair,
)
from gpustack.schemas.deeplink_staged_host import (
    BW150StagedRolePair,
    BW150StagedRolePorts,
    BW150StagedScheduledPair,
)
from gpustack.schemas.models import (
    Model,
    ModelInstance,
    ModelInstanceStateEnum as State,
)
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from gpustack.server.pd.deeplink_reservation_seal import (
    ADAPTER_NAMESPACE,
    STAGED_ADAPTER_NAMESPACE,
)
from gpustack.server.pd.runtime import bound_member_may_launch
from gpustack.utils.model_instance_workers import (
    get_model_instance_workloads,
    model_instance_legacy_stop,
)
from gpustack.worker.deeplink_native_ports import native_bw150_reserved_ports

PEER_STATES = frozenset(
    (
        State.SCHEDULED,
        State.INITIALIZING,
        State.DOWNLOADING,
        State.STARTING,
        State.RUNNING,
    )
)


def _matches_member(model, row, proof, role):
    bound = getattr(proof.pair, role)
    index = bound.device.gpu_index
    claim = getattr(row.computed_resource_claim, "vram", None)
    return (
        row.id == getattr(proof, f"{role}_instance_id")
        and row.role == role
        and row.worker_id == bound.worker_id
        and row.model_id == model.id
        and row.cluster_id == model.cluster_id
        and row.owner_principal_id == model.owner_principal_id
        and row.pd_revision_id == proof.revision_id
        and row.gpu_indexes == [index]
        and type(row.gpu_indexes[0]) is int
        and claim is not None
        and set(claim) == {index}
        and type(claim[index]) is int
        and 0 < claim[index] <= bound.device.memory_bytes
        and row.deleted_at is None
        and not row.spans_workers
        and model_instance_legacy_stop(row) is None
        and bound_member_may_launch(model, row)
    )


def _same_binding(sealed, current):
    # A newer heartbeat from the same Worker generation is routine. All
    # physical/artifact fields must still match the committed reservation.
    ignored = {"server_sequence", "received_at"}
    return (
        current.model_dump(exclude=ignored) == sealed.model_dump(exclude=ignored)
        and current.server_sequence >= sealed.server_sequence
        and current.received_at >= sealed.received_at
    )


def validate_native_bw150_role_placement(
    model: Model,
    member: ModelInstance,
    peer: ModelInstance,
    current_pair: BW150LocalRolePair,
    *,
    role: Literal["prefill", "decode"],
    state: State,
) -> BW150ScheduledPair:
    if (
        role not in ("prefill", "decode")
        or not isinstance(
            getattr(model.disaggregation, "deeplink_staged_profile", None),
            DeepLinkBW150LocalPD,
        )
        or model.deleted_at is not None
        or model.cluster_id is None
        or model.owner_principal_id is None
        or member.state != state
        or peer.state not in PEER_STATES
        or member.id == peer.id
        or get_model_instance_workloads(member) is not None
    ):
        raise DeepLinkArtifactMismatch("native role is not at its lifecycle boundary")
    if any(
        STAGED_ADAPTER_NAMESPACE in (row.adapter_state or {}) for row in (member, peer)
    ):
        raise DeepLinkArtifactMismatch("staged reservation cannot launch a native role")
    raw = (member.adapter_state or {}).get(ADAPTER_NAMESPACE)
    if raw is None or raw != (peer.adapter_state or {}).get(ADAPTER_NAMESPACE):
        raise DeepLinkArtifactMismatch("native placement seal missing or inconsistent")
    opposite = "decode" if role == "prefill" else "prefill"
    try:
        proof = BW150ScheduledPair.model_validate(raw)
    except ValidationError as exc:
        raise DeepLinkArtifactMismatch("invalid native placement seal") from exc
    if (
        proof.model_id != model.id
        or model.pd_revision_state is None
        or proof.execution_id != model.pd_revision_state.execution_id
        or not _matches_member(model, member, proof, role)
        or not _matches_member(model, peer, proof, opposite)
        or not _same_binding(proof.pair.prefill, current_pair.prefill)
        or not _same_binding(proof.pair.decode, current_pair.decode)
    ):
        raise DeepLinkArtifactMismatch("native placement binding changed")
    return proof


def resolve_native_bw150_role_start(
    model: Model,
    member: ModelInstance,
    peer: ModelInstance,
    current_pair: BW150LocalRolePair,
    *,
    role: Literal["prefill", "decode"],
) -> BW150RoleStart:
    """Resolve a STARTING role after its assigned ports have been published."""
    proof = validate_native_bw150_role_placement(
        model, member, peer, current_pair, role=role, state=State.STARTING
    )
    try:
        ports = native_bw150_reserved_ports(member)
        if peer.state in (State.STARTING, State.RUNNING) or (
            peer.port or peer.ports or peer.named_ports
        ):
            peer_ports = native_bw150_reserved_ports(peer)
            if set(ports.model_dump().values()) & set(peer_ports.model_dump().values()):
                raise ValueError("native peer port reservations overlap")
    except (AttributeError, ValueError) as exc:
        raise DeepLinkArtifactMismatch("invalid native launch reservation") from exc
    return BW150RoleStart(
        model_id=proof.model_id,
        revision_id=proof.revision_id,
        execution_id=proof.execution_id,
        model_instance_id=member.id,
        role_binding=getattr(current_pair, role),
        ports=ports,
    )


def validate_staged_bw150_role_placement(
    model: Model,
    member: ModelInstance,
    peer: ModelInstance,
    current_pair: BW150StagedRolePair,
    *,
    profile: DeepLinkBW150LocalStagedLab,
    role: Literal["prefill", "decode"],
    state: State,
) -> BW150StagedScheduledPair:
    # The profile comes from the bound execution, not a mutable saved edit.
    if (
        not isinstance(profile, DeepLinkBW150LocalStagedLab)
        or not isinstance(current_pair, BW150StagedRolePair)
        or role not in ("prefill", "decode")
        or model.deleted_at is not None
        or model.cluster_id is None
        or model.owner_principal_id is None
        or member.state != state
        or peer.state not in PEER_STATES
        or member.id == peer.id
        or get_model_instance_workloads(member) is not None
        or get_model_instance_workloads(peer) is not None
    ):
        raise DeepLinkArtifactMismatch("staged role is not at its lifecycle boundary")
    if any(ADAPTER_NAMESPACE in (row.adapter_state or {}) for row in (member, peer)):
        raise DeepLinkArtifactMismatch("native reservation cannot launch a staged role")
    raw = (member.adapter_state or {}).get(STAGED_ADAPTER_NAMESPACE)
    if raw is None or raw != (peer.adapter_state or {}).get(STAGED_ADAPTER_NAMESPACE):
        raise DeepLinkArtifactMismatch("staged placement seal missing or inconsistent")
    try:
        proof = BW150StagedScheduledPair.model_validate(raw)
    except ValidationError as exc:
        raise DeepLinkArtifactMismatch("invalid staged placement seal") from exc
    opposite = "decode" if role == "prefill" else "prefill"
    if (
        proof.model_id != model.id
        or model.pd_revision_state is None
        or proof.execution_id != model.pd_revision_state.execution_id
        or not _matches_member(model, member, proof, role)
        or not _matches_member(model, peer, proof, opposite)
        or not _same_binding(proof.pair.prefill, current_pair.prefill)
        or not _same_binding(proof.pair.decode, current_pair.decode)
    ):
        raise DeepLinkArtifactMismatch("staged placement binding changed")
    for row in (member, peer):
        bound = getattr(current_pair, row.role)
        if (
            row.computed_resource_claim.vram[bound.device.gpu_index]
            < bound.minimum_vram_bytes
        ):
            raise DeepLinkArtifactMismatch("staged claim below reviewed minimum")
    return proof


def staged_bw150_reserved_ports(member: ModelInstance) -> BW150StagedRolePorts:
    """Use only the actual persisted Worker API port; never allocate another."""
    if (
        type(member.port) is not int
        or member.ports != [member.port]
        or member.named_ports
    ):
        raise DeepLinkArtifactMismatch("invalid staged API-only reservation")
    try:
        return BW150StagedRolePorts(api=member.port)
    except ValidationError as exc:
        raise DeepLinkArtifactMismatch("invalid staged API-only reservation") from exc


def resolve_staged_bw150_role_ports(member, peer) -> BW150StagedRolePorts:
    ports = staged_bw150_reserved_ports(member)
    if (
        peer.state in (State.STARTING, State.RUNNING)
        or peer.port
        or peer.ports
        or peer.named_ports
    ):
        if staged_bw150_reserved_ports(peer).api == ports.api:
            raise DeepLinkArtifactMismatch("staged peer API port reservations overlap")
    return ports
