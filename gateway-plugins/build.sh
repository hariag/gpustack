#!/usr/bin/env bash
# Rebuild first-party Go extensions from the checked-in workspace.
set -euo pipefail

cd "$(dirname "$0")"
root="$(pwd -P)/../tokenflash_higress_plugins"
stage="$(mktemp -d)"
trap 'rm -rf -- "$stage"' EXIT
for module in extensions/tokenflash-*/go.mod; do
    dir="$(dirname "$module")"
    name="$(basename "$dir")"
    version="$(tr -d '\r\n' < "$dir/VERSION")"
    dest="$stage/plugins/$name/$version"
    mkdir -p "$dest"
    echo "Building $name $version"
    (
        cd "$dir"
        GOOS=wasip1 GOARCH=wasm go build -mod=readonly -trimpath \
            -buildvcs=false -ldflags="-s -w" -buildmode=c-shared \
            -o "$dest/plugin.wasm" .
    )
done
python3 - "$root" "$stage" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

root, stage = map(Path, sys.argv[1:])
plugins = json.loads((root / "manifest.json").read_text())["plugins"]
expected = {
    (name, info["latest"])
    for name, info in plugins.items()
    if name.startswith("tokenflash-")
}
compiled = list(stage.glob("plugins/*/*/plugin.wasm"))
if not expected or {(f.parent.parent.name, f.parent.name) for f in compiled} != expected:
    raise SystemExit("Extension directories and VERSION files must match manifest.json")
for binary in compiled:
    data = binary.read_bytes()
    if not data.startswith(b"\x00asm"):
        raise SystemExit(f"Invalid WebAssembly file {binary}")
    binary.with_name("metadata.txt").write_text(
        f"Plugin Name: {binary.parent.parent.name}\n"
        f"Size: {len(data)} bytes\n"
        f"SHA256: {hashlib.sha256(data).hexdigest()}\n"
    )
PY
cp -R "$stage/plugins/." "$root/plugins/"
