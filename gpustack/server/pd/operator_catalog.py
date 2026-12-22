"""Private, default-off adapter for the ordinary PD resolution pipeline."""

from __future__ import annotations

import json
import logging
import os
from pathlib import PurePosixPath
import re
import stat
from dataclasses import dataclass

from gpustack_runner.runner import Runner

from gpustack.scheduler.pd_artifact_platform import worker_matches_artifact_platform
from gpustack.schemas.models import get_backend, role_backend_field
from gpustack.server.pd.operator_engine_facts import (
    AuthorizedScope,
    EngineFacts,
    OperatorEngineFacts,
    worker_claims_approval,
)


_LOG = logging.getLogger(__name__)
_POLICY_ENV = "GPUSTACK_PD_OPERATOR_ENGINE_EVIDENCE_FILE"
_LIMIT = 256 * 1024


@dataclass(kw_only=True)
class _OperatorCatalogRow(Runner):
    # Ephemeral adapter, never written to official Runner source/catalog.
    image_manifest_digest: str
    operator_receipt_digest: str
    operator_config_digest: str
    operator_approval_digest: str
    operator_valid_until: int


def _pairs(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate policy fields")
    return obj


def _read_operator_file(path):
    resolved = PurePosixPath(path)
    if not resolved.is_absolute() or len(resolved.parts) < 3 or ".." in resolved.parts:
        raise ValueError("unsafe operator evidence path")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    allowed_owners = {0, os.geteuid()}
    fd = os.open("/", flags | os.O_DIRECTORY)
    try:
        for name in resolved.parts[1:-1]:
            child = os.open(name, flags | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
            metadata = os.fstat(fd)
            if metadata.st_uid not in allowed_owners or metadata.st_mode & 0o022:
                raise ValueError("operator policy directory is writable by others")
        file_fd = os.open(resolved.name, flags | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(file_fd, "rb") as handle:
            metadata = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode) or metadata.st_uid not in allowed_owners
                or metadata.st_mode & 0o022 or metadata.st_size > _LIMIT
            ):
                raise ValueError("untrusted operator evidence file")
            contents = handle.read(_LIMIT + 1)
            if len(contents) > _LIMIT:
                raise ValueError("operator evidence file exceeds size limit")
            # Detect a concurrent write to the open inode.
            final = os.fstat(handle.fileno())
            if (metadata.st_size, metadata.st_mtime_ns, metadata.st_ctime_ns) != (
                final.st_size, final.st_mtime_ns, final.st_ctime_ns,
            ):
                raise ValueError("operator evidence changed during read")
            return contents
    finally:
        os.close(fd)


def parse_operator_policy(contents):
    document = json.loads(contents, object_pairs_hook=_pairs)
    if type(document) is not dict or set(document) != {"schema_version", "engines"}:
        raise ValueError("unknown operator policy format")
    if type(document["schema_version"]) is not int or document["schema_version"] != 1 or type(document["engines"]) is not list:
        raise ValueError("unsupported operator policy schema")
    facts = []
    for row in document["engines"]:
        if type(row) is not dict or type(row.get("scope")) is not dict or type(row.get("dependencies")) is not dict:
            raise ValueError("invalid operator fact")
        parsed = {
            **row,
            "scope": AuthorizedScope(**row["scope"]),
            "dependencies": tuple(sorted(row["dependencies"].items())),
        }
        facts.append(EngineFacts(**parsed))
    return OperatorEngineFacts(facts, enabled=True)


def active_operator_facts():
    """Read trusted Server process configuration, never Model/Role env or JSON."""
    path = os.environ.get(_POLICY_ENV)
    if not path:
        return OperatorEngineFacts()
    try:
        return parse_operator_policy(_read_operator_file(path))
    except (AttributeError, OSError, OverflowError, TypeError, ValueError, RecursionError):
        _LOG.warning("Configured PD operator evidence could not be verified; ignoring it")
        return OperatorEngineFacts()


def _candidate_supports(worker, fact):
    status = worker.status
    scope = fact.scope
    return (
        worker.cluster_id == scope.cluster_id
        and worker.owner_principal_id == scope.principal_id
        and worker_claims_approval(
            getattr(status, "pd_execution_features", None), fact.approval_digest
        )
        and worker_matches_artifact_platform(worker, fact.platform)
        and any(
            (d.vendor or "").lower() == "nvidia" and (d.type or "").lower() == "cuda"
            for d in (getattr(status, "gpu_devices", None) or ())
        )
    )


def append_private_role_row(
    existing, registry, scope, deployment, role, eligible_workers, *, now,
):
    """Call only after ordinary tenant, Worker and role filtering."""
    target = role_backend_field(role, "image_name", deployment.image_name)
    if (
        not target or get_backend(deployment, role) != "vLLM"
        or role_backend_field(role, "run_command", deployment.run_command)
        or deployment.env or role.env
        or getattr(deployment, "volume_mounts", None) or getattr(role, "volume_mounts", None)
        or role.name not in {"prefill", "decode"}
        or deployment.disaggregation.mode != "vllm-nixl"
        or any(row.docker_image.removeprefix("docker.io/") ==
               target.removeprefix("docker.io/") for row in existing)
    ):
        return existing, None
    candidates = []
    for platform in ("linux/amd64", "linux/arm64"):
        fact = registry.lookup(scope, role.name, target, platform, now=now)
        if fact is not None and any(_candidate_supports(w, fact) for w in eligible_workers):
            candidates.append(fact)
    if len(candidates) != 1:
        return existing, None
    fact = candidates[0]
    if not re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", fact.cuda_runtime_version or ""):
        return existing, None
    row = _OperatorCatalogRow(
        backend="cuda", backend_version=fact.cuda_runtime_version,
        original_backend_version=fact.cuda_runtime_version, backend_variant="",
        service="vllm", service_version=fact.engine_version, platform=fact.platform,
        docker_image=fact.immutable_image, deprecated=False, dependencies=dict(fact.dependencies),
        image_manifest_digest=fact.manifest_digest,
        operator_receipt_digest=fact.probe_receipt_digest,
        operator_config_digest=fact.config_digest,
        operator_approval_digest=fact.approval_digest,
        operator_valid_until=fact.valid_until,
    )
    return [*existing, row], fact
