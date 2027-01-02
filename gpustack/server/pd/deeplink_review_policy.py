"""Server-managed, default-disabled native launch review policy."""

import hashlib
import os
import stat
from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    UUID4,
    ValidationError,
)

from gpustack.schemas.deeplink_local_launch import BW150LocalRuntimeArtifact
from gpustack.schemas.deeplink_staged_host import (
    BW150StagedRuntimeArtifact,
    DeepLinkBW150LocalStagedLab,
)
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch


class BW150ReviewedLaunchPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact: BW150LocalRuntimeArtifact
    prefill_minimum_vram_bytes: Annotated[int, Field(strict=True, gt=0)]
    decode_minimum_vram_bytes: Annotated[int, Field(strict=True, gt=0)]


class BW150ReviewedStagedPolicy(BaseModel):
    """Separate operator-reviewed scope for one current staged Worker."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact: BW150StagedRuntimeArtifact
    worker_id: Annotated[int, Field(strict=True, gt=0)]
    worker_uuid: Annotated[str, Field(min_length=1, max_length=128)]
    worker_server_generation: UUID4
    prefill_minimum_vram_bytes: Annotated[int, Field(strict=True, gt=0)]
    decode_minimum_vram_bytes: Annotated[int, Field(strict=True, gt=0)]


_POLICIES = TypeAdapter(tuple[BW150ReviewedLaunchPolicy, ...])
_STAGED_POLICIES = TypeAdapter(tuple[BW150ReviewedStagedPolicy, ...])
_MAX_BYTES = 1 << 20


def _load_policy(path: str | None, digest: str, adapter: TypeAdapter, kind: str):
    if not path:
        raise DeepLinkArtifactMismatch(f"{kind} review policy disabled")
    try:
        flags = (
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as f:
            meta = os.fstat(f.fileno())
            if (
                not stat.S_ISREG(meta.st_mode)
                or meta.st_size > _MAX_BYTES
                or (
                    os.name == "posix"
                    and (meta.st_uid not in (0, os.geteuid()) or meta.st_mode & 0o022)
                )
            ):
                raise DeepLinkArtifactMismatch(f"unsafe {kind} review policy file")
            raw = f.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise DeepLinkArtifactMismatch(f"{kind} review policy too large")
        policies = adapter.validate_json(raw)
    except (OSError, ValidationError) as exc:
        raise DeepLinkArtifactMismatch(
            f"{kind} review policy unavailable or invalid"
        ) from exc
    matches = [item for item in policies if item.artifact.profile_digest == digest]
    if len(matches) != 1:
        raise DeepLinkArtifactMismatch(f"{kind} review policy missing or ambiguous")
    return matches[0]


def load_bw150_review_policy(
    path: str | None, digest: str
) -> BW150ReviewedLaunchPolicy:
    return _load_policy(path, digest, _POLICIES, "native")


def get_bw150_review_policy(digest: str) -> BW150ReviewedLaunchPolicy:
    # Only the server operator's environment can select this private file.
    return load_bw150_review_policy(
        os.environ.get("GPUSTACK_DEEPLINK_BW150_REVIEW_POLICY_FILE"), digest
    )


def load_bw150_staged_review_policy(
    path: str | None,
    profile: DeepLinkBW150LocalStagedLab,
    *,
    worker_id: int,
    worker_uuid: str,
    worker_server_generation: UUID,
) -> BW150ReviewedStagedPolicy:
    """Read a separate review; never fall back to the native policy or a tag."""
    if not isinstance(profile, DeepLinkBW150LocalStagedLab):
        raise DeepLinkArtifactMismatch("staged review requires a staged profile")
    digest = "sha256:" + hashlib.sha256(profile.model_dump_json().encode()).hexdigest()
    policy = _load_policy(path, digest, _STAGED_POLICIES, "staged")
    if policy.artifact.base_manifest != profile.prefill.image:
        raise DeepLinkArtifactMismatch("staged review base manifest mismatch")
    if (
        type(worker_id) is not int
        or policy.worker_id != worker_id
        or policy.worker_uuid != worker_uuid
        or policy.worker_server_generation != worker_server_generation
    ):
        raise DeepLinkArtifactMismatch("staged review Worker scope mismatch")
    return policy


def get_bw150_staged_review_policy(
    profile: DeepLinkBW150LocalStagedLab,
    *,
    worker_id: int,
    worker_uuid: str,
    worker_server_generation: UUID,
) -> BW150ReviewedStagedPolicy:
    # Separate opt-in, not selected by the native review policy file.
    return load_bw150_staged_review_policy(
        os.environ.get("GPUSTACK_DEEPLINK_BW150_STAGED_REVIEW_POLICY_FILE"),
        profile,
        worker_id=worker_id,
        worker_uuid=worker_uuid,
        worker_server_generation=worker_server_generation,
    )
