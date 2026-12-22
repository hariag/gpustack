"""Server-managed, default-disabled native launch review policy."""

import os
import stat
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from gpustack.schemas.deeplink_local_launch import BW150LocalRuntimeArtifact
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch


class BW150ReviewedLaunchPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact: BW150LocalRuntimeArtifact
    prefill_minimum_vram_bytes: Annotated[int, Field(strict=True, gt=0)]
    decode_minimum_vram_bytes: Annotated[int, Field(strict=True, gt=0)]


_POLICIES = TypeAdapter(tuple[BW150ReviewedLaunchPolicy, ...])
_MAX_BYTES = 1 << 20


def load_bw150_review_policy(
    path: str | None, digest: str
) -> BW150ReviewedLaunchPolicy:
    if not path:
        raise DeepLinkArtifactMismatch("native review policy disabled")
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
                raise DeepLinkArtifactMismatch("unsafe native review policy file")
            raw = f.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise DeepLinkArtifactMismatch("native review policy too large")
        policies = _POLICIES.validate_json(raw)
    except (OSError, ValidationError) as exc:
        raise DeepLinkArtifactMismatch(
            "native review policy unavailable or invalid"
        ) from exc
    matches = [item for item in policies if item.artifact.profile_digest == digest]
    if len(matches) != 1:
        raise DeepLinkArtifactMismatch("native review policy missing or ambiguous")
    return matches[0]


def get_bw150_review_policy(digest: str) -> BW150ReviewedLaunchPolicy:
    # Only the server operator's environment can select this private file.
    return load_bw150_review_policy(
        os.environ.get("GPUSTACK_DEEPLINK_BW150_REVIEW_POLICY_FILE"), digest
    )
