"""Verify an operator-pinned staged BW150 adapter without executing it.

Integrity only: this does not approve the package, provenance or deployment.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from gpustack.worker.deeplink_staged_bootstrap import read_reviewed_adapter_package


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        _, source = read_reviewed_adapter_package(str(args.root), args.manifest_sha256)
    except (OSError, ValueError, RuntimeError) as exc:
        # Report category only: OSError may expose private directory names.
        print(
            f"STAGED_ADAPTER_INTEGRITY_REJECTED ({type(exc).__name__})",
            file=sys.stderr,
        )
        return 1
    print(
        json.dumps(
            {
                "integrity_verified": True,
                "manifest_sha256": args.manifest_sha256,
                "entry_source_sha256": "sha256:" + hashlib.sha256(source).hexdigest(),
                "admission_verified": False,
                "provenance_verified": False,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
