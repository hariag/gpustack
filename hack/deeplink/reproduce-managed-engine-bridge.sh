#!/usr/bin/env bash
# Cross-container CPU acceptance only. No model/GPU/production modification.
set -euo pipefail
umask 077
image="${1:?existing local CPU management image digest}"
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
test "$(id -u)" -gt 0
docker image inspect "$image" >/dev/null
out=$(mktemp -d "${TMPDIR:-/tmp}/deeplink-managed-bridge.XXXXXXXX")
mkdir "$out/owner"
engine="dot-deeplink-managed-engine-${out##*.}"
worker="dot-deeplink-managed-worker-${out##*.}"
cleanup() {
    rc=$?
    trap - EXIT
    docker stop -t 7 "$engine" >/dev/null 2>&1 || true
    docker stop -t 7 "$worker" >/dev/null 2>&1 || true
    test ! -e "$out/owner/owner.sock" || { echo UNCONFIRMED_SOCKET_CLEANUP; exit 3; }
    rmdir "$out/owner"
    test -z "$(docker ps -aq --filter name="$engine")"
    test -z "$(docker ps -aq --filter name="$worker")"
    echo "BOTH_CONTAINERS_AND_PRIVATE_SOCKET_REMOVED"
    echo "Evidence directory: $out"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT HUP TERM
opts=(--rm --pull=never --runtime=runc --network none --read-only
    --cap-drop ALL --security-opt no-new-privileges --cpus 1 --memory 1.5g
    --user "$(id -u):$(id -g)" -e NVIDIA_VISIBLE_DEVICES=void -e CUDA_VISIBLE_DEVICES=-1
    -e HOME=/tmp -e PYTHONPATH=/src -e PYTHONDONTWRITEBYTECODE=1
    --tmpfs /tmp:rw,nosuid,nodev,size=150m -v "$repo:/src:ro" -v "$out/owner:/owner"
    -w /src --entrypoint /bin/bash)
checks='test -z "$(find /dev \( -name "nvidia*" -o -name kfd -o -name dri -o -name infiniband -o -name "rdma*" \) -print)"; echo NO_GPU_OR_RDMA_DEVICE_NODES; readlink /proc/self/ns/net; exec python3 -m gpustack.native_prefill.probe_engine_bridge "$0" /owner/owner.sock'
docker run "${opts[@]}" --name "$engine" "$image" -ec "$checks" engine >"$out/engine.log" 2>&1 &
engine_job=$!
for i in $(seq 1 30); do
    if test -S "$out/owner/owner.sock" && grep -q ENGINE_BRIDGE_READY "$out/engine.log"; then break; fi
    sleep 1
done
test -S "$out/owner/owner.sock"
docker inspect --format 'engine runtime={{.HostConfig.Runtime}} network={{.HostConfig.NetworkMode}} id={{.Id}}' "$engine"
docker run "${opts[@]}" --name "$worker" "$image" -ec "$checks" worker | tee "$out/worker.log"
docker stop -t 7 "$engine" >/dev/null
wait "$engine_job"
cat "$out/engine.log"
sha256sum "$out/engine.log" "$out/worker.log"
