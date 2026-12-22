#!/usr/bin/env bash
# Run only on a specifically approved registry-cache host. Does not start an image.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
manifest="${1:?raw official platform manifest file}"
archive="${2:?archive whose config and all layers match the official platform manifest}"
tag=docker.io/vllm/vllm-router:v0.1.17-x86_64
out=$(mktemp)
trap 'rm -f -- "$out"' EXIT
python3 "$here/verify-official-vllm-router.py" "$manifest" "$archive" >"$out"
expect=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["config"])' "$out")
test "$(df -Pm /data | awk 'NR==2{print $4}')" -gt 3400
test "$(df -Pm / | awk 'NR==2{print $4}')" -gt 2400
if current=$(sudo -n docker image inspect "$tag" --format '{{.Id}}' 2>/dev/null); then
  if test "$current" != "$expect"; then
    echo 'Refusing to replace an existing canonical tag with different contents.' >&2; exit 1
  fi
fi
# Reject unexpected extra tag mutations from an otherwise correct archive.
python3 - "$archive" "$tag" <<'PY'
import json,sys,tarfile
with tarfile.open(sys.argv[1],"r:") as tar:
    image,=json.load(tar.extractfile("manifest.json"))
    if image.get("RepoTags") != [sys.argv[2]]:
        raise ValueError("unexpected archive tag")
PY
sudo -n docker load -i "$archive"
test "$(sudo -n docker image inspect "$tag" --format '{{.Id}}')" = "$expect"
test "$(sudo -n docker image inspect "$tag" --format '{{.Os}}/{{.Architecture}}')" = linux/amd64
sudo -n docker image inspect "$tag" --format '{{json .RootFS.Layers}}' | python3 -c '
import json,sys,tarfile
actual=json.load(sys.stdin)
with tarfile.open(sys.argv[1],"r:") as tar:
    row,=json.load(tar.extractfile("manifest.json"))
    cfg=json.load(tar.extractfile(row["Config"]))
    if actual != cfg["rootfs"]["diff_ids"]:
        raise ValueError("loaded rootfs does not match the approved OCI config")
' "$archive"
test "$(df -Pm /data | awk 'NR==2{print $4}')" -gt 2200
cat "$out"
echo 'Verified contents loaded successfully; no image started. Archive import does not claim RepoDigests retention.'
