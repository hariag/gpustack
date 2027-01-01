"""Verify a staged copy of historical BW150/6000D experiment materials.

This is a file-integrity check only, not a worker attestation or admission gate.
"""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath


def verify(root: Path, expected: dict[str, str]) -> list[str]:
    root = root.resolve(strict=True)
    errors = []
    for name, digest in sorted(expected.items()):
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            errors.append(f"invalid manifest path: {name}")
            continue
        candidate = root.joinpath(*relative.parts)
        try:
            resolved = candidate.resolve(strict=True)
            if not resolved.is_relative_to(root) or not resolved.is_file():
                errors.append(f"outside or non-file: {name}")
                continue
            with resolved.open("rb") as stream:
                hasher = hashlib.sha256()
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    hasher.update(chunk)
                actual = hasher.hexdigest()
        except (OSError, RuntimeError):
            errors.append(f"missing or unreadable: {name}")
            continue
        if actual != digest:
            errors.append(f"content mismatch: {name}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", choices=("prefill", "decode"), required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(
        Path(__file__).with_name("bw150-role-materials.json").read_text()
    )
    expected = manifest["roles"][args.role]["files"]
    errors = verify(args.root, expected)
    for error in errors:
        print(error)
    if errors:
        return 1
    print(
        f"STATIC_MATERIALS_MATCH {args.role} files={len(expected)}; "
        "admission remains unverified"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
