"""Anonymous, revision-specific metadata for explicitly mirrored HF snapshots."""

import asyncio
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
import re
from time import monotonic
from typing import Optional

from tokenflash.utils.public_hf import anonymous_session, public_json, public_manifest
from tokenflash.utils.source_revision import model_revision, public_endpoint

_JSON_LIMIT = 4 * 1024 * 1024


@dataclass(frozen=True)
class PublicSnapshot:
    endpoint: str
    repo_id: str
    revision: str

    def files(self, *, root_only: bool) -> list[dict]:
        listing = _cached_metadata(self, "", int(monotonic() // 60))
        return [
            {"name": name, "size": size}
            for name, size in listing.items()
            if not root_only or "/" not in name
        ]

    def read_json(self, name: str) -> Optional[dict]:
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9._-]{0,127}\.json", name):
            raise ValueError("Only root JSON metadata is supported")
        minute = int(monotonic() // 60)
        listing = _cached_metadata(self, "", minute)
        if name not in listing:
            return None
        if listing[name] > _JSON_LIMIT:
            raise ValueError("Public HF metadata exceeds the size limit")
        return deepcopy(_cached_metadata(self, name, minute))


def public_snapshot(model) -> Optional[PublicSnapshot]:
    endpoint = public_endpoint(model)
    if not endpoint:
        return None
    revision = model_revision(model)
    if not revision or model.source != "huggingface":
        raise ValueError("Public HF metadata requires an exact HF revision")
    return PublicSnapshot(endpoint, model.huggingface_repo_id, revision)


def metadata_source_key(model, identifier: Optional[str]) -> Optional[str]:
    snapshot = public_snapshot(model)
    if snapshot:
        return f"{snapshot.endpoint}/{snapshot.repo_id}@{snapshot.revision}"
    return identifier


async def _fetch(snapshot: PublicSnapshot, name: str) -> dict:
    async with asyncio.timeout(12), anonymous_session() as client:
        if not name:
            manifest = await public_manifest(
                client, snapshot.repo_id, snapshot.revision
            )
            listing = {}
            for file in manifest["siblings"]:
                size = file.get("size")
                if type(size) is not int or size < 0:
                    raise ValueError("Missing public HF file size")
                listing[file["rfilename"]] = size
            return listing
        url = (
            f"{snapshot.endpoint}/{snapshot.repo_id}/resolve/{snapshot.revision}/{name}"
        )
        data = await public_json(client, url, max_bytes=_JSON_LIMIT)
        if not isinstance(data, dict):
            raise ValueError("Invalid public HF JSON metadata")
        return data


@lru_cache(maxsize=12)
def _cached_metadata(snapshot: PublicSnapshot, name: str, minute: int) -> dict:
    """Bound reuse to a single minute. Failed reads are never cached."""
    # All Hub readers run on a scheduler executor thread.
    return asyncio.run(_fetch(snapshot, name))
