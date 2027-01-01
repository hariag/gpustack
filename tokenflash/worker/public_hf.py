"""Download an explicitly selected public HF snapshot into a private staging area."""

import asyncio
import hashlib
from pathlib import Path
import re
from typing import Callable, Optional
from urllib.parse import quote

from tokenflash.utils.path_security import resolve_safe_path
from tokenflash.utils.public_hf import (
    ENDPOINT,
    anonymous_session,
    public_get,
    public_manifest,
)


def _checksum(entry: dict, size: int):
    lfs = entry.get("lfs")
    if lfs is not None:
        if not isinstance(lfs, dict) or lfs.get("size", size) != size:
            raise ValueError("Invalid public model LFS metadata")
        digest = lfs.get("sha256")
        algorithm = hashlib.sha256()
    else:
        # Git hashes the blob header together with its data. An LFS blobId
        # identifies the pointer file, so use the actual LFS digest above.
        digest = entry.get("blobId")
        algorithm = hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
    if not isinstance(digest, str) or not re.fullmatch(
        rf"[0-9a-f]{{{algorithm.digest_size * 2}}}", digest
    ):
        raise ValueError("Public model file has no verifiable checksum")
    return algorithm, digest


async def _download_file(client, entry, base_url, root, cancel_check, progress, total):
    name = entry["rfilename"]
    target = resolve_safe_path(
        name,
        base_dir=root,
        reject_absolute_relative=True,
        reject_dotdot_segments=True,
        allow_base_itself=False,
    )
    if target != root / name:
        raise ValueError("Unexpected symlink in public model download")
    size = entry["size"]
    checksum, expected = _checksum(entry, size)
    received = 0
    target.parent.mkdir(parents=True, exist_ok=True)
    async with public_get(client, base_url + quote(name, safe="/")) as response:
        with target.open("xb") as stream:
            async for chunk in response.content.iter_chunked(1024 * 1024):
                if cancel_check:
                    cancel_check()
                received += len(chunk)
                if received > size:
                    raise ValueError("Public model file exceeds its declared size")
                checksum.update(chunk)
                stream.write(chunk)
                if progress and chunk:
                    progress(name, received, total)
    if received != size or checksum.hexdigest() != expected:
        raise ValueError("Public model file size or checksum mismatch")


async def _download(repo_id, revision, root, cancel_check, progress):
    async with anonymous_session() as client:
        manifest = await public_manifest(client, repo_id, revision)
        total = 0
        for entry in manifest["siblings"]:
            size = entry.get("size")
            if type(size) is not int or size < 0:
                raise ValueError("Public model file has no valid size")
            total += size
        base = f"{ENDPOINT}/{repo_id}/resolve/{revision}/"
        for entry in manifest["siblings"]:
            if cancel_check:
                cancel_check()
            await _download_file(
                client, entry, base, root, cancel_check, progress, total
            )


def download_public_snapshot(
    repo_id: str,
    revision: str,
    directory: Path,
    cancel_check: Optional[Callable[[], None]] = None,
    progress: Optional[Callable[[str, int, int], None]] = None,
) -> None:
    """Report file name, cumulative file bytes and total bytes before publication."""
    root = resolve_safe_path(directory)
    if directory.is_symlink() or any(root.iterdir()):
        raise ValueError("Public downloads require an empty staging directory")
    asyncio.run(_download(repo_id, revision, root, cancel_check, progress))
