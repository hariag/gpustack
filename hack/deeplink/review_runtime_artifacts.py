#!/usr/bin/env python3
"""Compare local DeepLink lab artifacts to the recorded bytes, read-only."""

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat

import stage_c500_lmcache_layout as lmcache

_MIB = 1024 * 1024
_PATCH = Path(__file__).resolve().parent / "patches" / "ucx-1.23.0-netlink-done.patch"


@dataclass(frozen=True)
class Pin:
    label: str
    digest: str
    max_bytes: int


_UCX_SOURCE = Pin(
    "ucx_source_release",
    "a4e354935de55083a7c52a81ee245bd439af96d216362dbf9c996970fc2230ce",
    32 * _MIB,
)
_UCX_RELEASE = Pin(
    "ucx_release_runtime",
    "95bfc0d68ff83ebac98f284bddb611f6d52a032cdd573515fc5a4f866bceb2bf",
    128 * _MIB,
)
_UCX_PATCH = Pin(
    "ucx_netlink_patch",
    "68f53c524cdc6fcae5a90e4c3808a2e6958c6b802ef008f3c61decb7e26ab802",
    64 * 1024,
)
_UCS_LAB = Pin(
    "lab_rebuilt_libucs",
    "05604e8e358afaa8ede282539e1f82af0143e21702329b8b56016b0d7a0ea056",
    128 * _MIB,
)


class ArtifactError(ValueError):
    """A known mismatch; messages may name the role but never local paths."""


def _open_regular(path: Path, pin: Pin):
    # Refuse special files before consuming any bytes. On Linux, O_NONBLOCK
    # avoids waiting on a named pipe and O_NOFOLLOW rejects symlinks at open.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        if path.is_symlink():
            raise ArtifactError(f"{pin.label}: expected a regular file")
        descriptor = os.open(path, flags)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise ArtifactError(f"{pin.label}: expected a regular file")
            if not 0 < info.st_size <= pin.max_bytes:
                raise ArtifactError(f"{pin.label}: invalid file size")
            stream = os.fdopen(descriptor, "rb")
            descriptor = -1  # The returned stream now owns the descriptor.
            return stream
        finally:
            if descriptor != -1:
                os.close(descriptor)
    except OSError:
        raise ArtifactError(f"{pin.label}: cannot open file") from None


def _checked(path: Path, pin: Pin, *, keep: bool = False):
    digest = sha256()
    size = 0
    contents = bytearray()
    try:
        with _open_regular(path, pin) as stream:
            while piece := stream.read(_MIB):
                size += len(piece)
                if size > pin.max_bytes:
                    raise ArtifactError(f"{pin.label}: exceeds size limit")
                digest.update(piece)
                if keep:
                    contents.extend(piece)
    except OSError:
        raise ArtifactError(f"{pin.label}: cannot read file") from None
    value = digest.hexdigest()
    if value != pin.digest:
        raise ArtifactError(f"{pin.label}: SHA-256 mismatch")
    return {"label": pin.label, "sha256": value, "bytes": size}, bytes(contents)


def _receipt(artifact: str, stage: str, components: list[dict]) -> dict:
    return {
        "artifact": artifact,
        "stage": stage,
        "verification": "offline_file_bytes_only",
        "components": components,
        "oci_manifest_verified": False,
        "runtime_or_deployment_verified": False,
    }


def verify_ucx(source: Path, release: Path, libucs: Path | None = None) -> dict:
    components = [
        _checked(source, _UCX_SOURCE)[0],
        _checked(release, _UCX_RELEASE)[0],
        _checked(_PATCH, _UCX_PATCH)[0],
    ]
    if libucs is not None:
        components.append(_checked(libucs, _UCS_LAB)[0])
    stage = "inputs_and_lab_libucs" if libucs is not None else "inputs_only"
    return _receipt("nvidia-ucx-correction", stage, components)


def verify_lmcache(original: Path, overlay: Path) -> dict:
    pin_source = Pin("c500_lmcache_vendor_utils", lmcache.SOURCE_SHA, 64 * 1024)
    pin_overlay = Pin("c500_lmcache_layout_overlay", lmcache.OVERLAY_SHA, 64 * 1024)
    source_entry, source_bytes = _checked(original, pin_source, keep=True)
    output_entry, output_bytes = _checked(overlay, pin_overlay, keep=True)
    try:
        rebuilt = lmcache.build_overlay(source_bytes)
    except (ValueError, SyntaxError):
        raise ArtifactError("c500_lmcache_layout_overlay: replay failed") from None
    if rebuilt != output_bytes:
        raise ArtifactError("c500_lmcache_layout_overlay: replay differs")
    return _receipt(
        "c500-lmcache-layout", "replayed_overlay", [source_entry, output_entry]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="artifact", required=True)
    ucx = sub.add_parser("ucx", help="Verify release inputs and optionally lab libucs")
    ucx.add_argument("--source", type=Path, required=True)
    ucx.add_argument("--release", type=Path, required=True)
    ucx.add_argument("--libucs", type=Path)
    c500 = sub.add_parser(
        "c500-lmcache", help="Verify the vendor file and replay its overlay"
    )
    c500.add_argument("--original", type=Path, required=True)
    c500.add_argument("--overlay", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.artifact == "ucx":
            receipt = verify_ucx(args.source, args.release, args.libucs)
        else:
            receipt = verify_lmcache(args.original, args.overlay)
    except ArtifactError as exc:
        parser.exit(2, f"Artifact verification failed: {exc}\n")
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
