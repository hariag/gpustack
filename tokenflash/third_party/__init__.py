"""Read-only packaged tools, with an optional administrator-managed override."""

import hashlib
import json
from pathlib import Path
from typing import Optional

from tokenflash.utils import platform
from tokenflash.utils.compat_importlib import pkg_resources

BUILTIN_GGUF_PARSER_VERSION = "v0.32.0"
BUILTIN_FASTFETCH_VERSION = "2.25.0.1"
VERSIONS = {
    "gguf-parser": BUILTIN_GGUF_PARSER_VERSION,
    "fastfetch": BUILTIN_FASTFETCH_VERSION,
}


def tools_root() -> Path:
    return Path(pkg_resources.files("tokenflash.third_party"))


def tool_paths(system: str) -> dict:
    suffix = ".exe" if system == "windows" else ""
    return {name + suffix: Path(name) / (name + suffix) for name in VERSIONS}


def validate_tools(root: Path, system: str, arch: str, *, bundled=False) -> dict:
    """Validate the complete pair before publishing or using the shipped binaries."""
    try:
        versions = json.loads((root / "versions.json").read_bytes())
    except (OSError, ValueError) as exc:
        raise ValueError("Missing or invalid tool versions.json.") from exc
    metadata = root / "tools.json"
    hashes = None
    if bundled or metadata.is_file():
        try:
            info = json.loads(metadata.read_bytes())
            if info["system"] != system or info["arch"] != arch:
                raise ValueError("Tool archive does not match the requested platform.")
            hashes = info["sha256"]
            if not isinstance(hashes, dict):
                raise TypeError()
        except (OSError, TypeError, KeyError) as exc:
            raise ValueError("Missing or invalid tools.json.") from exc
    for exe, rel in tool_paths(system).items():
        target = root / rel
        version = VERSIONS[rel.parent.name]
        if (
            not isinstance(versions, dict)
            or versions.get(exe) != version
            or not target.is_file()
            or not target.stat().st_size
        ):
            raise ValueError(f"Dependency tools require {exe} {version}.")
        if hashes is not None:
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            if digest != hashes.get(exe):
                raise ValueError(f"Dependency tool checksum mismatch for {exe}.")
    return versions


def resolve_tools(system: Optional[str] = None, arch: Optional[str] = None) -> Path:
    """Only select a matched installed override or the current platform's bundle."""
    system = system or platform.system()
    arch = arch or platform.arch()
    root = tools_root()
    cache = root / "bin"
    if system not in ("linux", "darwin", "windows") or arch not in ("amd64", "arm64"):
        return cache
    bundle = root / "bundled" / f"{system}-{arch}"
    if not bundle.is_dir():
        return cache
    if (cache / "versions.json").is_file():
        try:
            validate_tools(cache, system, arch)
        except ValueError:
            return bundle
        return cache
    return bundle


def executable(name: str) -> Path:
    system = platform.system()
    return (
        resolve_tools(system) / name / (name + (".exe" if system == "windows" else ""))
    )
