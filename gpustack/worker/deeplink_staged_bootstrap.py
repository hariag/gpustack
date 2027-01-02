"""Load only an explicitly operator-pinned isolated staged adapter package.

Never a model parameter, public deployment option, or generic plugin loader.
The Worker must be standalone, non-root and inside a loopback-only namespace.
"""

import hashlib
from importlib.abc import SourceLoader
from importlib.util import module_from_spec, spec_from_loader
import json
import os
import re
import socket
import stat
import sys
from pathlib import Path, PurePosixPath

from gpustack.server.pd.deeplink_staged_activation import STAGED_ENABLE_ENV
from gpustack.worker.deeplink_staged_runtime import IsolatedStagedRuntimeOwner

ADAPTER_ROOT_ENV = "GPUSTACK_DEEPLINK_BW150_STAGED_ADAPTER_ROOT"
ADAPTER_MANIFEST_ENV = "GPUSTACK_DEEPLINK_BW150_STAGED_ADAPTER_MANIFEST_SHA256"
MANIFEST = "adapter-manifest.json"
ENTRY = "gpustack_deeplink_staged_adapter.py"
MAX_FILE = 2 * 1024 * 1024
MAX_TREE = 32 * 1024 * 1024
MAX_FILES = 512


def _digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _read_file(path, limit):
    fd = os.open(
        path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    )
    with os.fdopen(fd, "rb") as file:
        meta = os.fstat(file.fileno())
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_size > limit
            or meta.st_uid not in (0, os.geteuid())
            or meta.st_mode & 0o022
        ):
            raise ValueError("unsafe staged adapter file")
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("oversized staged adapter file")
    return data


def _safe_directory(path):
    meta = path.lstat()
    if (
        not stat.S_ISDIR(meta.st_mode)
        or meta.st_uid not in (0, os.geteuid())
        or meta.st_mode & 0o022
    ):
        raise ValueError("unsafe staged adapter directory")


def read_reviewed_adapter_package(root, manifest_digest):
    if not isinstance(manifest_digest, str) or not re.fullmatch(
        r"sha256:[0-9a-f]{64}", manifest_digest
    ):
        raise ValueError("staged adapter manifest must be explicitly SHA256 pinned")
    path = Path(root)
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("staged adapter root must be a canonical local directory")
    _safe_directory(path)
    raw = _read_file(path / MANIFEST, 1024 * 1024)
    if _digest(raw) != manifest_digest:
        raise ValueError("staged adapter manifest digest mismatch")
    manifest = json.loads(raw)
    if (
        type(manifest) is not dict
        or set(manifest) != {"version", "entries"}
        or type(manifest["version"]) is not int
        or manifest["version"] != 1
        or type(manifest["entries"]) is not dict
        or not 1 <= len(manifest["entries"]) <= MAX_FILES
        or ENTRY not in manifest["entries"]
    ):
        raise ValueError("invalid staged adapter manifest")
    entries = manifest["entries"]
    actual = set()
    for directory, subdirs, files in os.walk(path, followlinks=False):
        for name in subdirs:
            _safe_directory(Path(directory) / name)
        for name in files:
            actual.add((Path(directory) / name).relative_to(path).as_posix())
    if actual != set(entries) | {MANIFEST} or MANIFEST in entries:
        raise ValueError("staged adapter file set differs from reviewed manifest")
    total = 0
    entry_source = None
    for relative, digest in sorted(entries.items()):
        rel = PurePosixPath(relative)
        if (
            rel.is_absolute()
            or not rel.name
            or ".." in rel.parts
            or str(rel) != relative
            or chr(92) in relative
            or not isinstance(digest, str)
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
        ):
            raise ValueError("invalid staged adapter entry")
        data = _read_file(path / relative, MAX_FILE)
        total += len(data)
        if total > MAX_TREE or _digest(data) != digest:
            raise ValueError("staged adapter byte digest or tree limit mismatch")
        if relative == ENTRY:
            entry_source = data
    return path, entry_source


class _ReviewedEntryLoader(SourceLoader):
    """Load only the fixed entry from its verified bytes, never disk or bytecode."""

    def __init__(self, root: Path, source: bytes):
        self._filename = str(root / ENTRY)
        self._source = source

    def get_filename(self, fullname: str) -> str:
        if fullname != Path(ENTRY).stem:
            raise ImportError("unexpected staged adapter name")
        return self._filename

    def get_data(self, path: str) -> bytes:
        if path != self._filename:
            raise OSError("only the verified staged entry is available")
        return self._source


async def install_after_registration(worker):
    if os.environ.get(STAGED_ENABLE_ENV) != "1":
        return
    if (
        worker._is_embedded
        or worker.worker_ip() != "127.0.0.1"
        or os.geteuid() == 0
        or {name for _, name in socket.if_nameindex()} != {"lo"}
    ):
        raise ValueError(
            "reviewed staged adapter requires isolated non-root loopback Worker"
        )
    root, source = read_reviewed_adapter_package(
        os.environ.get(ADAPTER_ROOT_ENV, ""), os.environ.get(ADAPTER_MANIFEST_ENV)
    )
    # All package bytes were checked before importing any adapter code. The
    # process is a single explicitly isolated operator-owned Worker lifetime.
    entry_name = Path(ENTRY).stem
    imports = {p.stem for p in root.glob("*.py")}
    if (root / "exact-router").is_dir():
        imports.add("dlrouter")
    if any(name in sys.modules for name in imports):
        raise ValueError("staged adapter module already imported before review")
    loader = _ReviewedEntryLoader(root, source)
    spec = spec_from_loader(entry_name, loader)
    if spec is None:
        raise ImportError("missing staged adapter module spec")
    module = module_from_spec(spec)
    old_path = sys.path[:]
    old_bytecode_policy = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(root))
        if (root / "exact-router").is_dir():
            sys.path.insert(0, str(root / "exact-router"))
        sys.modules[entry_name] = module
        loader.exec_module(module)
        await module.install(worker)
        if not isinstance(
            getattr(worker._serve_manager, "_staged_bw150_runtime", None),
            IsolatedStagedRuntimeOwner,
        ):
            raise ValueError(
                "reviewed staged adapter did not install the expected runtime owner"
            )
    except BaseException:
        sys.modules.pop(entry_name, None)
        sys.path[:] = old_path
        sys.dont_write_bytecode = old_bytecode_policy
        raise
