"""Local copies of public ModelScope metadata used by the control plane."""

from functools import cache
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Optional

_ROOT = Path(__file__).resolve().parents[1] / "assets" / "model-defaults"


@cache
def _manifest() -> dict:
    return json.loads((_ROOT / "manifest.json").read_bytes())


def read_model_default(
    repo: Optional[str], filename: str, cache_dir: Optional[str]
) -> Optional[dict[str, Any]]:
    """Use only exact, public repository/file pairs. Never load repository code."""
    if (
        not repo
        or os.getenv("MODELSCOPE_DOMAIN")
        or os.getenv("MODELSCOPE_ENDPOINT")
        or os.getenv("MODELSCOPE_PREFER_AI_SITE")
        or os.getenv("TOKENFLASH_MODEL_DEFAULTS", "true").lower()
        in ("false", "0", "off")
    ):
        return None
    record = _manifest().get(repo, {}).get(filename)
    if not record:
        return None
    if cache_dir:
        existing = Path(cache_dir) / "model_scope" / repo / filename
        if existing.is_file():
            # The operator's copy always wins, even when the file is malformed.
            return json.loads(existing.read_bytes())
    data = (_ROOT / repo / filename).read_bytes()
    if hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError(
            f"Bundled model metadata checksum mismatch for {repo}/{filename}"
        )
    return json.loads(data)
