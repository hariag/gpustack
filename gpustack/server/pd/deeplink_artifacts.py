"""Internal, read-only artifact review. Never grants deployment admission."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
from typing import Literal, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, PositiveInt, model_validator

from gpustack.schemas.deeplink import (
    DeepLinkBW150To6000D,
    DeepLinkStagedProfile,
    Digest,
    PinnedImage,
)
from gpustack.schemas.pd_mode_resolution import PDImageArtifact

Role = Literal["prefill", "decode"]
Flavor = Literal["plain", "lmcache-composed"]
_MAX_OBSERVATION_AGE = timedelta(minutes=5)


class DeepLinkArtifactMismatch(ValueError):
    pass


class RoleRuntimeArtifact(BaseModel):
    """Effective runtime provenance pinned by a server-owned review record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # OCI image references must come from registry child-manifest verification,
    # never a locally reported image config ID.
    platform: Literal["linux/amd64"]
    base_manifest: PinnedImage
    launch_manifest: PinnedImage
    overlay_digest: Digest | None = None
    mapped_libraries_digest: Digest
    hma_enabled: bool
    layout_adapter_digest: Digest | None = None

    @model_validator(mode="after")
    def reject_ambiguous_overlay(self) -> "RoleRuntimeArtifact":
        if self.overlay_digest and self.base_manifest != self.launch_manifest:
            raise ValueError("review a derived image or a managed overlay, not both")
        return self

    @property
    def has_correction(self) -> bool:
        return (
            self.base_manifest.rsplit("@", 1)[1]
            != self.launch_manifest.rsplit("@", 1)[1]
            or self.overlay_digest is not None
        )


class ReviewedRoleArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    profile_digest: Digest
    flavor: Flavor
    role: Role
    runtime: RoleRuntimeArtifact


class RoleArtifactObservation(BaseModel):
    """Facts from a future authenticated collector, never from a request body."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    profile_digest: Digest
    flavor: Flavor
    role: Role
    worker_id: PositiveInt
    worker_generation: PositiveInt
    vendor: Literal["metax", "hygon", "nvidia"]
    accelerator: Literal["C500", "BW150", "RTX PRO 6000D"]
    hardware_runtime: Literal["maca", "dcu", "cuda"]
    runtime: RoleRuntimeArtifact
    compatibility_digest: Digest
    measured_at: datetime


@dataclass(frozen=True)
class StagedRoleArtifact:
    artifact: PDImageArtifact
    managed_overlay_digest: str | None
    worker_id: int
    worker_generation: int


def profile_digest(profile: DeepLinkStagedProfile) -> str:
    """Bind immutable role inputs and model/tokenizer/KV parity to a review."""
    return "sha256:" + hashlib.sha256(profile.model_dump_json().encode()).hexdigest()


def review_role_artifacts(
    profile: DeepLinkStagedProfile,
    flavor: Flavor,
    *,
    allowlist: Sequence[ReviewedRoleArtifact] = (),
    observations: Sequence[RoleArtifactObservation] = (),
    current_generations: Mapping[int, int] | None = None,
    now: datetime,
) -> dict[Role, StagedRoleArtifact]:
    """Project exactly one reviewed, currently observed artifact per role.

    The caller must establish authenticity and scope of allowlist, worker
    facts and generations. No network calls, persistence, plan, or token are
    produced here. Nothing calls this from the deployment path.
    """
    bw150 = isinstance(profile, DeepLinkBW150To6000D)
    if bw150 and flavor != "plain":
        raise DeepLinkArtifactMismatch(
            "BW150 LMCache composed role artifacts remain unverified"
        )
    digest = profile_digest(profile)
    artifacts: dict[Role, StagedRoleArtifact] = {}
    workers = set()
    compatibility_digests = set()
    for role, endpoint in (("prefill", profile.prefill), ("decode", profile.decode)):
        reviewed = _one(allowlist, digest, flavor, role, "reviewed bundle")
        observed = _one(observations, digest, flavor, role, "worker observation")
        runtime = reviewed.runtime
        if runtime.base_manifest != endpoint.image or runtime != observed.runtime:
            raise DeepLinkArtifactMismatch(f"{role}: artifact mismatch")
        if (
            bw150 or role == "decode" or flavor == "lmcache-composed"
        ) and not runtime.has_correction:
            raise DeepLinkArtifactMismatch(f"{role}: stock image is not eligible")
        if runtime.hma_enabled != (flavor == "plain" and not bw150):
            raise DeepLinkArtifactMismatch(
                f"{role}: HMA does not match the reviewed flavor"
            )
        if (
            role == "prefill"
            and flavor == "lmcache-composed"
            and not runtime.layout_adapter_digest
        ):
            raise DeepLinkArtifactMismatch("prefill: composed layout adapter missing")
        _check_worker(observed, endpoint, current_generations or {}, now)
        if observed.worker_id in workers:
            raise DeepLinkArtifactMismatch(
                "prefill and decode workers must be distinct"
            )
        workers.add(observed.worker_id)
        compatibility_digests.add(observed.compatibility_digest)
        artifacts[role] = StagedRoleArtifact(
            artifact=PDImageArtifact(
                image_name=runtime.launch_manifest,
                platform=runtime.platform,
                manifest_digest=runtime.launch_manifest.rsplit("@", 1)[1],
            ),
            managed_overlay_digest=runtime.overlay_digest,
            worker_id=observed.worker_id,
            worker_generation=observed.worker_generation,
        )
    if len(compatibility_digests) != 1:
        raise DeepLinkArtifactMismatch(
            "prefill and decode compatibility digests differ"
        )
    return artifacts


def _one(records, digest, flavor, role, description):
    matches = [
        item
        for item in records
        if (item.profile_digest, item.flavor, item.role) == (digest, flavor, role)
    ]
    if len(matches) != 1:
        raise DeepLinkArtifactMismatch(f"{role}: missing or ambiguous {description}")
    return matches[0]


def _check_worker(observed, endpoint, generations, now) -> None:
    if (observed.vendor, observed.accelerator, observed.hardware_runtime) != (
        endpoint.vendor,
        endpoint.accelerator,
        endpoint.runtime,
    ):
        raise DeepLinkArtifactMismatch(f"{observed.role}: wrong hardware")
    if generations.get(observed.worker_id) != observed.worker_generation:
        raise DeepLinkArtifactMismatch(
            f"{observed.role}: stale or unknown worker generation"
        )
    if (
        now.utcoffset() is None
        or observed.measured_at.utcoffset() is None
        or not timedelta(0) <= now - observed.measured_at <= _MAX_OBSERVATION_AGE
    ):
        raise DeepLinkArtifactMismatch(
            f"{observed.role}: stale or invalid observation time"
        )
