#!/usr/bin/env bash
# CPU-only bounded daemon credential rotation; no model or device access.
set -euo pipefail
test "$(df -Pm / | awk 'NR==2{print $4}')" -gt 4700
wheel=$(realpath -e -- "${1:?approved locally cached official wheel}")
test -f "$wheel"
base=lmcache-0.5.8-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl
echo "4ec775bda3a8c5f1f5b1ef0bbc441b666db86b57c3c2a7bcba47a4f6550b07cd  $wheel" | sha256sum -c
here=$(cd "$(dirname "$0")" && pwd)
docker run --rm --pull never -i --runtime runc --network none --read-only \
  --cap-drop ALL --security-opt no-new-privileges --cpus 2 --memory 3g --pids-limit 210 \
  --tmpfs /tmp:rw,exec,nosuid,nodev,size=320m -e NVIDIA_VISIBLE_DEVICES=void \
  -e PYTHONDONTWRITEBYTECODE=1 --mount "type=bind,src=$wheel,dst=/official/$base,readonly" \
  --entrypoint /usr/bin/timeout \
  sha256:26a0b9eeec3868f7084e94a4075483340046a311f246868405bbe4882876bdff \
  120 python3 - < "$here/probe-clean-lmcache-epoch.py"
