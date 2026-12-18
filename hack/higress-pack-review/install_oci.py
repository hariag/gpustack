#!/usr/bin/env python3
"""Install and attest the deterministic overlay in an opt-in local OCI build."""

import argparse
import hashlib
import importlib.metadata
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIST = "gpustack-higress-plugins"
PACKAGE = "gpustack_higress_plugins"
PLUGIN = "gpustack-token-usage"


def digest(path):
    with path.open("rb") as stream:
        sha = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def check(path, expected):
    if not path.is_file() or digest(path) != expected:
        raise ValueError(f"content does not match lock: {path.name}")


def verify_installed(inputs, lock, review):
    """Read the actual installed package; don't trust the build's filenames."""
    stem = "review" if review else "stock"
    dist = list(importlib.metadata.distributions(name=DIST))
    expected = inputs[f"{stem}_version"]
    if len(dist) != 1 or dist[0].version != expected:
        raise ValueError(f"expected exactly one installed {DIST} {expected}")
    root = dist[0].locate_file(PACKAGE)
    manifest_path = root / "manifest.json"
    check(manifest_path, lock[f"{stem}_manifest_sha256"])
    manifest = json.loads(manifest_path.read_text())
    module = inputs[f"{stem}_module"]
    if (
        manifest["version"] != expected
        or manifest["plugins"][PLUGIN]["latest"] != module
    ):
        raise ValueError("installed manifest does not select the locked module")
    plugins = root / "plugins" / PLUGIN
    fallback = inputs["stock_module"]
    check(plugins / fallback / "plugin.wasm", lock["stock_wasm_sha256"])
    if review:
        check(
            plugins / module / "plugin.wasm",
            inputs["deterministic_review_wasm_sha256"],
        )
    return dist[0], module


def verify_runtime(lock, fixture_python_root=None):
    if fixture_python_root is None:
        package = importlib.metadata.distribution("gpustack").locate_file("gpustack")
    else:
        package = fixture_python_root / "gpustack"
    for path, expected in lock["runtime_files"].items():
        local = Path(path)
        if not local.is_absolute():
            local = package / local.relative_to("gpustack")
        check(local, expected)
    gateway_run = Path("/etc/s6-overlay/s6-rc.d/gateway/run")
    if not os.access(gateway_run, os.X_OK):
        raise ValueError("S6 gateway runner is not executable")
    for path in (gateway_run, Path("/etc/s6-overlay/scripts/base.sh")):
        subprocess.run(["bash", "-n", str(path)], check=True)


def verify_wheel(wheel_dir, inputs):
    wheel = wheel_dir / f"{PACKAGE}-{inputs['review_version']}-py3-none-any.whl"
    check(wheel, inputs["deterministic_review_wheel_sha256"])
    return wheel


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel-dir", required=True, type=Path)
    parser.add_argument("--receipt", required=True, type=Path)
    parser.add_argument("--fixture-python-root", type=Path)
    parser.add_argument("--portable-source", type=Path)
    args = parser.parse_args()
    inputs = json.loads((HERE / "inputs.lock.json").read_text())
    lock = json.loads((HERE / "oci.lock.json").read_text())
    if args.portable_source is not None:
        check(args.portable_source / "uv.lock", lock["portable_lock_sha256"])
        check(
            args.portable_source / "pyproject.toml", lock["portable_pyproject_sha256"]
        )
    elif args.fixture_python_root is None:
        parser.error("--portable-source is required outside the OCI fixture")
    wheel = verify_wheel(args.wheel_dir, inputs)
    verify_runtime(lock, args.fixture_python_root)
    verify_installed(inputs, lock, review=False)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "install",
            "--no-cache-dir",
            "--no-index",
            "--no-deps",
            "--force-reinstall",
            str(wheel.resolve()),
        ],
        check=True,
    )
    dist, module = verify_installed(inputs, lock, review=True)
    if args.fixture_python_root is None:
        subprocess.run([sys.executable, "-m", "pip", "--isolated", "check"], check=True)
    record = {
        "fixture_only": args.fixture_python_root is not None,
        "release_ready": False,
        "ready_runtime_commit": lock["ready_runtime_commit"],
        "portable_lock_sha256": lock["portable_lock_sha256"],
        "distribution_version": dist.version,
        "wheel_sha256": inputs["deterministic_review_wheel_sha256"],
        "manifest_sha256": lock["review_manifest_sha256"],
        "active_wasm_version": module,
        "active_wasm_sha256": inputs["deterministic_review_wasm_sha256"],
        "stock_wasm_sha256": lock["stock_wasm_sha256"],
        "runtime_files": lock["runtime_files"],
    }
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    with args.receipt.open("x") as f:
        f.write(json.dumps(record, sort_keys=True, indent=2) + "\n")
    print("HARIAG_OCI_HIGRESS_REVIEW", json.dumps(record, sort_keys=True))


if __name__ == "__main__":
    main()
