"""Experimental immutable private intake for measured, operator-approved PD artifacts.

This module is not imported by the live preview. It must only be instantiated
from Server operator-owned, independently validated policy. It is not a
schema for model request JSON, and it never edits the packaged Runner catalog.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from types import MappingProxyType


_DIGEST = r"sha256:[0-9a-f]{64}"
_REPO = r"(?:[a-z0-9.-]+(?::[0-9]+)?/)(?:[a-z0-9][a-z0-9_.-]*/)*[a-z0-9][a-z0-9_.-]*"
_VERSION = r"[0-9]+\.[0-9]+\.[0-9]+(?:\.post[0-9]+)?"
WORKER_CAPABILITY = "operator-engine-evidence-v1"
_ROLES = frozenset({"prefill", "decode"})


@dataclass(frozen=True)
class AuthorizedScope:
    """Only the normal Server tenant/cluster authorization may create this."""
    principal_id: int
    cluster_id: int

    def __post_init__(self):
        if (
            type(self.principal_id) is not int or self.principal_id <= 0
            or type(self.cluster_id) is not int or self.cluster_id <= 0
        ):
            raise ValueError("invalid operator fact scope")


@dataclass(frozen=True)
class EngineFacts:
    scope: AuthorizedScope
    role: str
    repository: str
    manifest_digest: str
    config_digest: str
    platform: str
    engine_version: str
    dependencies: tuple[tuple[str, str], ...]
    probe_receipt_digest: str
    valid_until: int
    cuda_runtime_version: str | None = None

    def __post_init__(self):
        if (
            type(self.scope) is not AuthorizedScope or self.role not in _ROLES
            or not re.fullmatch(_REPO, self.repository)
            or self.platform not in {"linux/amd64", "linux/arm64"}
            or not re.fullmatch(_VERSION, self.engine_version)
            or not all(re.fullmatch(_DIGEST, digest) for digest in (
                self.manifest_digest, self.config_digest, self.probe_receipt_digest,
            ))
            or type(self.valid_until) is not int or self.valid_until <= 0
        ):
            raise ValueError("unsupported operator PD image facts")
        if type(self.dependencies) is not tuple or any(
            type(pair) is not tuple or len(pair) != 2
            or not re.fullmatch(r"[a-z0-9_.-]+", pair[0])
            or not re.fullmatch(_VERSION, pair[1])
            for pair in self.dependencies
        ):
            raise ValueError("invalid measured dependencies")
        dependencies = dict(self.dependencies)
        if len(dependencies) != len(self.dependencies):
            raise ValueError("ambiguous measured dependencies")
        if dependencies.get("vllm") != self.engine_version or "nixl" not in dependencies:
            raise ValueError("versioned vLLM and NIXL measurements are required")

    @property
    def immutable_image(self) -> str:
        return f"{self.repository}@{self.manifest_digest}"

    @property
    def identity(self):
        return self.scope, self.role, self.immutable_image, self.platform

    @property
    def approval_digest(self) -> str:
        """Bind scope, role, exact artifact, CUDA/deps, evidence and lifetime."""
        doc = {**asdict(self), "dependencies": sorted(self.dependencies)}
        canonical = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
        return "sha256:" + hashlib.sha256(canonical).hexdigest()

    def assert_runtime_image(self, *, manifest_digest: str, config_digest: str) -> None:
        if manifest_digest != self.manifest_digest or config_digest != self.config_digest:
            raise ValueError("runtime image differs from approved PD facts")


class OperatorEngineFacts:
    """Preview callers may look up a match; they cannot manufacture entries."""

    def __init__(self, facts=(), *, enabled=False):
        facts = tuple(facts)
        table = {item.identity: item for item in facts}
        if len(table) != len(facts):
            raise ValueError("more than one receipt for the same scoped artifact")
        self._facts = MappingProxyType(table)
        self._enabled = enabled is True

    @property
    def enabled(self):
        return self._enabled

    def lookup(self, scope, role, immutable_image, platform, *, now):
        if (
            not self._enabled or type(scope) is not AuthorizedScope
            or not all(isinstance(field, str) for field in (role, immutable_image, platform))
            or type(now) is not int or now < 0
        ):
            return None
        match = self._facts.get((scope, role, immutable_image, platform))
        return match if match and now < match.valid_until else None

    def snapshot_digest(self):
        """Can be salted into native preview commit context; never a token."""
        doc = {
            "enabled": self._enabled,
            "facts": [
                {**asdict(value), "dependencies": sorted(value.dependencies)}
                for value in sorted(
                    self._facts.values(), key=lambda item: (
                        item.scope.principal_id, item.scope.cluster_id,
                        item.role, item.immutable_image, item.platform,
                    ),
                )
            ] if self._enabled else [],
        }
        content = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
        return "sha256:" + hashlib.sha256(content).hexdigest()


def worker_claim(digest: str) -> str:
    """One feature on the authenticated Worker's existing status channel."""
    if not isinstance(digest, str) or not re.fullmatch(_DIGEST, digest):
        raise ValueError("invalid Worker operator approval digest")
    return f"{WORKER_CAPABILITY}:{digest}"


def worker_claims_approval(features, digest):
    if not isinstance(digest, str) or not re.fullmatch(_DIGEST, digest):
        return False
    return WORKER_CAPABILITY in (features or ()) and worker_claim(digest) in (features or ())
