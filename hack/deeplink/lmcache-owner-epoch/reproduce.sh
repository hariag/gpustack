#!/usr/bin/env bash
set -euo pipefail
umask 077
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
wheel="$(realpath -e "${1:?pristine LMCache 0.5.8 wheel extraction}")"
model="$(realpath -e "${2:?Qwen3-0.6B local path}")"
image="${3:?installed local pinned image}"
devices="${4:?three idle GPU indices, e.g. 0,1,2}"
[[ "$devices" =~ ^([0-9]+,){2}[0-9]+$ ]] || exit 64
IFS=, read -r a b c <<<"$devices"
[[ "$a" != "$b" && "$a" != "$c" && "$b" != "$c" ]] || exit 64
[[ "$(id -u)" != 0 ]] || { echo "Run as unprivileged Docker user"; exit 64; }
docker image inspect "$image" >/dev/null
lab="$(mktemp -d "${TMPDIR:-/tmp}/deeplink-epoch.XXXXXXXX")"
echo "Evidence directory: $lab"
mkdir "$lab/gate"
cp -a "$wheel" "$lab/wheel"
patch -s -p1 -d "$lab/wheel" < "$here/daemon-epoch.patch"
cp "$here"/{run.sh,check.py,dot_lease_probe.py,lease_entry.py} "$lab/"
docker run --rm --pull=never --name "dot-deeplink-${lab##*.}" \
    --label dot.deeplink=owner-native-epoch --gpus "\"device=$devices\"" \
    --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
    --memory 38g --cpus 12 --pids-limit 650 --user "$(id -u):$(id -g)" \
    --shm-size 5g --tmpfs /tmp:rw,exec,nosuid,nodev,size=2500m \
    --mount "type=bind,src=$lab/wheel,dst=/checked-wheel,readonly" \
    --mount "type=bind,src=$model,dst=/models/qwen,readonly" \
    --mount "type=bind,src=$lab,dst=/out" --entrypoint /usr/bin/timeout \
    "$image" -k 12 355 /bin/bash /out/run.sh 2>&1 | tee "$lab/smoke.log"
