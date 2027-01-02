"""Store a native review binding within the scheduler's placement transaction.

This does not give the Worker a lease. The private launch path must revalidate
the same model/member generation, current Worker incarnation and reserved ports
before using a seal. Until then the staged profile remains publicly rejected.
"""

import logging

from gpustack.schemas.deeplink import DeepLinkBW150LocalPD, DeepLinkBW150LocalStagedLab
from gpustack.schemas.models import Model, ModelInstance
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    profile_digest,
)
from gpustack.server.pd.deeplink_review_policy import get_bw150_review_policy
from gpustack.server.pd.deeplink_staged_activation import staged_isolated_enabled
from gpustack.server.pd.deeplink_scheduled_binding import (
    resolve_native_bw150_scheduled_pair,
    resolve_staged_bw150_scheduled_pair,
)

logger = logging.getLogger(__name__)

ADAPTER_NAMESPACE = "deeplink_bw150_reservation"
STAGED_ADAPTER_NAMESPACE = "deeplink_bw150_staged_reservation"


async def seal_native_bw150_placement(
    session, model: Model, placed: list[ModelInstance]
):
    """Called after locked group placement, before the one batch commit."""
    profile = getattr(
        getattr(model, "disaggregation", None), "deeplink_staged_profile", None
    )
    if isinstance(profile, DeepLinkBW150LocalStagedLab):
        if not staged_isolated_enabled():
            raise DeepLinkArtifactMismatch("staged Worker activation is not enabled")
        return await seal_staged_bw150_placement(session, model, placed)
    if not isinstance(profile, DeepLinkBW150LocalPD):
        return None
    members = [row for row in placed if row.role in ("prefill", "decode")]
    if (
        len(members) != 2
        or {r.role for r in members} != {"prefill", "decode"}
        or members[0].worker_id is None
        or members[0].worker_id != members[1].worker_id
    ):
        raise DeepLinkArtifactMismatch(
            "native reservation requires one same-host role pair"
        )
    # Server policy, not public deployment input, determines the reviewed minima.
    policy = get_bw150_review_policy(profile_digest(profile))
    ids = {row.role: row.id for row in members}
    # Flush is not commit. It makes staged allocations visible to the
    # current-reading resolver while all Worker/member locks are retained.
    await session.flush()
    proof = await resolve_native_bw150_scheduled_pair(
        session,
        model_id=model.id,
        worker_id=members[0].worker_id,
        prefill_instance_id=ids["prefill"],
        decode_instance_id=ids["decode"],
        reviewed_artifacts=(policy.artifact,),
        minimum_vram_bytes=(
            policy.prefill_minimum_vram_bytes,
            policy.decode_minimum_vram_bytes,
        ),
    )
    serialized = proof.model_dump(mode="json", exclude_none=True)
    # No silent replacement of a previous seal: recovery must retire the
    # old launch authority before a retry may create a new one.
    for row in members:
        if STAGED_ADAPTER_NAMESPACE in (row.adapter_state or {}):
            raise DeepLinkArtifactMismatch(
                "staged reservation must be retired before native"
            )
        old = (row.adapter_state or {}).get(ADAPTER_NAMESPACE)
        if old is not None and old != serialized:
            raise DeepLinkArtifactMismatch(
                "existing native reservation must be retired"
            )
    for row in members:
        row.adapter_state = {**(row.adapter_state or {}), ADAPTER_NAMESPACE: serialized}
    await session.flush()
    return proof


async def seal_staged_bw150_placement(
    session, model: Model, placed: list[ModelInstance]
):
    """Prepare a separate seal; caller owns the atomic placement transaction.

    The Scheduler dispatches this only under explicit isolated activation.
    It never commits.
    """
    profile = getattr(
        getattr(model, "disaggregation", None), "deeplink_staged_profile", None
    )
    if not isinstance(profile, DeepLinkBW150LocalStagedLab):
        raise DeepLinkArtifactMismatch("staged reservation requires staged profile")
    members = [row for row in placed if row.role in ("prefill", "decode")]
    if (
        len(members) != 2
        or {r.role for r in members} != {"prefill", "decode"}
        or members[0].worker_id is None
        or members[0].worker_id != members[1].worker_id
    ):
        raise DeepLinkArtifactMismatch(
            "staged reservation requires one same-host role pair"
        )
    ids = {row.role: row.id for row in members}
    await session.flush()
    proof = await resolve_staged_bw150_scheduled_pair(
        session,
        model_id=model.id,
        worker_id=members[0].worker_id,
        prefill_instance_id=ids["prefill"],
        decode_instance_id=ids["decode"],
    )
    serialized = proof.model_dump(mode="json", exclude_none=True)
    for row in members:
        if ADAPTER_NAMESPACE in (row.adapter_state or {}):
            raise DeepLinkArtifactMismatch(
                "native reservation must be retired before staged"
            )
        old = (row.adapter_state or {}).get(STAGED_ADAPTER_NAMESPACE)
        if old is not None and old != serialized:
            raise DeepLinkArtifactMismatch(
                "existing staged reservation must be retired"
            )
    for row in members:
        row.adapter_state = {
            **(row.adapter_state or {}),
            STAGED_ADAPTER_NAMESPACE: serialized,
        }
    await session.flush()
    return proof


def native_bw150_requires_atomic_group(model: Model) -> bool:
    profile = getattr(
        getattr(model, "disaggregation", None), "deeplink_staged_profile", None
    )
    return isinstance(profile, (DeepLinkBW150LocalPD, DeepLinkBW150LocalStagedLab))


async def guard_native_bw150_placement(
    session, model: Model, placed: list[ModelInstance]
) -> bool:
    try:
        await seal_native_bw150_placement(session, model, placed)
    except DeepLinkArtifactMismatch as exc:
        await session.rollback()
        logger.warning("Native BW150 reservation was fenced: %s", exc)
        return False
    return True
