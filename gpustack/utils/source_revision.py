"""Checkpoint pinning shared by admission, file allocation and Worker launch."""

from hashlib import sha256
from pathlib import Path
import re
from typing import Optional

from gpustack.utils.path_security import resolve_safe_path

REVISION = "TOKENFLASH_SOURCE_REVISION"
_PREFIX = "rev:"
_COMMIT = re.compile(r"[a-fA-F0-9]{40}")


def _check_source(source) -> None:
    if (
        source.source not in ("huggingface", "model_scope")
        or getattr(source, "huggingface_filename", None)
        or getattr(source, "model_scope_file_path", None)
    ):
        raise ValueError(
            "Pinned revisions require a complete HF or ModelScope snapshot"
        )


def model_revision(model) -> Optional[str]:
    env = getattr(model, "env", None) or {}
    if any(
        REVISION in (getattr(role, "env", None) or {})
        for role in getattr(model, "roles", None) or []
    ):
        raise ValueError("Pinned revisions cannot be set on individual roles")
    if REVISION not in env:
        return None
    revision = env[REVISION]
    if not isinstance(revision, str) or not _COMMIT.fullmatch(revision):
        raise ValueError(f"{REVISION} must be a 40-digit hexadecimal commit")
    _check_source(model)
    if (
        getattr(model, "roles", None)
        or getattr(model, "disaggregation", None)
        or getattr(model, "distributed_inference_across_workers", False)
        or getattr(model, "lora_list", None)
        or getattr(getattr(model, "speculative_config", None), "enabled", False)
    ):
        raise ValueError(
            "Pinned revisions require single-node replicas without roles, "
            "distributed inference, adapters or speculative decoding"
        )
    return revision.lower()


def revision_index(source, worker_id: int, revision: str) -> str:
    _check_source(source)
    if not worker_id or not _COMMIT.fullmatch(revision):
        raise ValueError("Missing Worker or unsupported checkpoint revision")
    key = f"{worker_id}:{source.model_source_index}"
    return f"{_PREFIX}{revision.lower()}:{sha256(key.encode()).hexdigest()}"


def is_pinned(file) -> bool:
    index = getattr(file, "source_index", None)
    return isinstance(index, str) and index.startswith(_PREFIX)


def file_revision(file) -> Optional[str]:
    if not is_pinned(file):
        return None
    revision = file.source_index.split(":")[1]
    if file.source_index != revision_index(file, file.worker_id, revision):
        raise ValueError("Pinned snapshot identity mismatch")
    return revision


def snapshot_path(source, worker_id: int, revision: str, cache_dir: str) -> Path:
    identity = revision_index(source, worker_id, revision).rsplit(":", 1)[1]
    base = resolve_safe_path(cache_dir)
    relative = Path("revisions") / identity / revision / "snapshot"
    path = resolve_safe_path(relative, base_dir=base, allow_base_itself=False)
    if path != base / relative:
        raise ValueError("Unsafe pinned snapshot path")
    return path


def verify_pinned_path(
    source, worker_id: int, revision: str, path: str, cache_dir: str
) -> None:
    target = snapshot_path(source, worker_id, revision, cache_dir)
    if not path or resolve_safe_path(path) != target or not target.is_dir():
        raise ValueError("Resolved model path does not match its pinned revision")
    marker = target / ".tokenflash-revision"
    if marker.is_symlink() or not marker.is_file() or marker.read_text() != revision:
        raise ValueError("Incomplete pinned snapshot")


def prepare_snapshot_mount(target: Path) -> None:
    """Allow a non-root runtime to read just the snapshot via its read-only bind."""
    # A private parent also protects snapshots downloaded by an older Worker.
    target.parent.chmod(0o700)
    for entry in target.rglob("*"):
        if entry.is_symlink() or not (entry.is_dir() or entry.is_file()):
            raise ValueError("Unexpected entry in pinned snapshot")
        if entry.is_dir():
            entry.chmod(0o755)
        elif entry.stat().st_nlink == 1:
            entry.chmod(0o644)
        else:
            raise ValueError("Unexpected hard link in pinned snapshot")
    target.chmod(0o755)
