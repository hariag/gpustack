"""Internal, read-only artifact review. Never grants deployment admission."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import re
from uuid import UUID
from typing import Annotated, Literal, Mapping, Sequence

from pydantic import (
    BaseModel,
    ConfigDict,
    NonNegativeInt,
    PositiveInt,
    StringConstraints,
    model_validator,
)

from gpustack.schemas.deeplink import (
    DeepLinkBW150LocalPD,
    DeepLinkBW150LocalStagedLab,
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
    lmcache_native_digest: Digest | None = None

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


class BW150DeviceIdentity(BaseModel):
    """Runtime probe identity, not a user-configured index or a board serial."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    worker_uuid: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    gpu_uuid: Annotated[str, StringConstraints(pattern=r"^GPU-[1-9a-f][0-9a-f]{0,15}$")]
    pci_bdf: Annotated[
        str, StringConstraints(pattern=r"^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$")
    ]
    gpu_index: NonNegativeInt


def verify_bw150_role_device(
    expected: BW150DeviceIdentity,
    *,
    hip_uuid: str,
    pci_bdf: str,
    visible_device_count: int,
) -> None:
    """Validate the runtime's physical device against the scheduled identity.

    DTK exposes the hexadecimal RSMI identifier as ASCII bytes in its HIP UUID.
    This is the reviewed BW150 format only; unknown formats are not guessed.
    """
    try:
        raw = UUID(hip_uuid).bytes.decode("ascii")
    except (ValueError, AttributeError) as exc:
        raise DeepLinkArtifactMismatch("unrecognized BW150 HIP UUID") from exc
    if not re.fullmatch(r"[0-9a-f]{16}", raw) or int(raw, 16) == 0:
        raise DeepLinkArtifactMismatch("unrecognized BW150 HIP UUID")
    if (
        visible_device_count != 1
        or expected.gpu_uuid != f"GPU-{int(raw, 16):x}"
        or expected.pci_bdf != pci_bdf
    ):
        raise DeepLinkArtifactMismatch(
            "BW150 role did not bind the expected physical device"
        )


class BW150InventoryObservation(BaseModel):
    """Current native hardware inventory from the authenticated worker collector."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    worker_id: PositiveInt
    worker_generation: PositiveInt
    device: BW150DeviceIdentity
    measured_at: datetime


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
    device: BW150DeviceIdentity | None = None


@dataclass(frozen=True)
class StagedRoleArtifact:
    artifact: PDImageArtifact
    managed_overlay_digest: str | None
    worker_id: int
    worker_generation: int
    device: BW150DeviceIdentity | None = None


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
    current_devices: Sequence[BW150InventoryObservation] = (),
    now: datetime,
) -> dict[Role, StagedRoleArtifact]:
    """Project exactly one reviewed, currently observed artifact per role.

    The caller must establish authenticity and scope of allowlist, worker
    facts and generations. No network calls, persistence, plan, or token are
    produced here. Nothing calls this from the deployment path.
    """
    if isinstance(profile, DeepLinkBW150LocalStagedLab):
        raise DeepLinkArtifactMismatch(
            "staged transport needs the dedicated local review policy"
        )
    local_bw = isinstance(profile, DeepLinkBW150LocalPD)
    bw150 = isinstance(profile, (DeepLinkBW150To6000D, DeepLinkBW150LocalPD))
    if local_bw and flavor != "lmcache-composed":
        raise DeepLinkArtifactMismatch("BW150 local PD requires the composed flavor")
    if bw150 and not local_bw and flavor != "plain":
        raise DeepLinkArtifactMismatch(
            "BW150 LMCache composed role artifacts remain unverified"
        )
    digest = profile_digest(profile)
    artifacts: dict[Role, StagedRoleArtifact] = {}
    selected_observations: list[RoleArtifactObservation] = []
    workers = set()
    compatibility_digests = set()
    for role, endpoint in (("prefill", profile.prefill), ("decode", profile.decode)):
        reviewed = _one(allowlist, digest, flavor, role, "reviewed bundle")
        observed = _one(observations, digest, flavor, role, "worker observation")
        runtime = reviewed.runtime
        if runtime.base_manifest != endpoint.image or runtime != observed.runtime:
            raise DeepLinkArtifactMismatch(f"{role}: artifact mismatch")
        _check_runtime(runtime, role, flavor, bw150, local_bw)
        _check_worker(observed, endpoint, current_generations or {}, now)
        if not local_bw and observed.worker_id in workers:
            raise DeepLinkArtifactMismatch(
                "prefill and decode workers must be distinct"
            )
        workers.add(observed.worker_id)
        selected_observations.append(observed)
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
            device=observed.device if local_bw else None,
        )
    if local_bw:
        _check_local_bw_devices(selected_observations, current_devices, now)
        _check_local_bw_image(selected_observations)
    if len(compatibility_digests) != 1:
        raise DeepLinkArtifactMismatch(
            "prefill and decode compatibility digests differ"
        )
    return artifacts


def _check_runtime(runtime, role, flavor, bw150, local_bw) -> None:
    if (
        bw150 or role == "decode" or flavor == "lmcache-composed"
    ) and not runtime.has_correction:
        raise DeepLinkArtifactMismatch(f"{role}: stock image is not eligible")
    if runtime.hma_enabled != (flavor == "plain" and not bw150):
        raise DeepLinkArtifactMismatch(
            f"{role}: HMA does not match the reviewed flavor"
        )
    if role == "prefill" and flavor == "lmcache-composed":
        if local_bw:
            if not runtime.lmcache_native_digest:
                raise DeepLinkArtifactMismatch(
                    "prefill: native LMCache material missing"
                )
        elif not runtime.layout_adapter_digest:
            raise DeepLinkArtifactMismatch("prefill: composed layout adapter missing")


def _check_local_bw_image(observations: Sequence[RoleArtifactObservation]) -> None:
    a, b = (x.runtime for x in observations)
    if (a.launch_manifest, a.overlay_digest) != (b.launch_manifest, b.overlay_digest):
        raise DeepLinkArtifactMismatch(
            "BW150 local PD requires the same launch artifact"
        )


def _check_local_bw_devices(
    observations: Sequence[RoleArtifactObservation],
    inventory: Sequence[BW150InventoryObservation],
    now: datetime,
) -> None:
    a, b = observations
    if a.worker_id != b.worker_id or a.worker_generation != b.worker_generation:
        raise DeepLinkArtifactMismatch(
            "BW150 local PD requires the same current worker"
        )
    if a.device is None or b.device is None:
        raise DeepLinkArtifactMismatch(
            "BW150 local PD requires native device observations"
        )
    if a.device.worker_uuid != b.device.worker_uuid:
        raise DeepLinkArtifactMismatch("BW150 local PD worker identity mismatch")
    if not _distinct_devices([a.device, b.device]):
        raise DeepLinkArtifactMismatch(
            "prefill and decode must be distinct physical devices"
        )
    # A caller must supply the complete current native inventory. An ambiguous
    # device map can misroute a process even if the selected UUID looks unique.
    current = [item for item in inventory if item.worker_id == a.worker_id]
    if not current or not _distinct_devices([item.device for item in current]):
        raise DeepLinkArtifactMismatch("missing or ambiguous current BW150 inventory")
    for item in current:
        if (
            item.worker_generation != a.worker_generation
            or item.device.worker_uuid != a.device.worker_uuid
            or not _fresh(item.measured_at, now)
        ):
            raise DeepLinkArtifactMismatch("stale or incorrect current BW150 inventory")
    for observed in (a, b):
        if observed.device not in [item.device for item in current]:
            raise DeepLinkArtifactMismatch("role device not in current BW150 inventory")


def _distinct_devices(devices: Sequence[BW150DeviceIdentity]) -> bool:
    return all(
        len({getattr(d, field) for d in devices}) == len(devices)
        for field in ("gpu_uuid", "pci_bdf", "gpu_index")
    )


def _fresh(measured_at: datetime, now: datetime) -> bool:
    return (
        now.utcoffset() is not None
        and measured_at.utcoffset() is not None
        and timedelta(0) <= now - measured_at <= _MAX_OBSERVATION_AGE
    )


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
    if not _fresh(observed.measured_at, now):
        raise DeepLinkArtifactMismatch(
            f"{observed.role}: stale or invalid observation time"
        )
