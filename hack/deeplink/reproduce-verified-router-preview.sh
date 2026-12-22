#!/usr/bin/env bash
# Dedicated normal Server/PG (no devices) and one real inventory-only Worker.
set -euo pipefail
umask 077
indices="${1:?three comma-separated approved physical GPU indexes}"
frozen="${2:?frozen venv}"
receipt="${3:?reviewed product wheel directory}"
tools="${4:?reviewed worker tools}"
model_dir="${5:?read-only cached Qwen model folder}"
test -f "$model_dir/config.json"
locked_runner="${6:?official locked Runner wheel}"
here=$(cd "$(dirname "$0")" && pwd)
image=sha256:a7c450c4d1b7a8578dc761b2377bbf6ce94c6c72db56f4867fd2b4e6c47016dd
d=$(mktemp -d /tmp/dot-isolated-gpu-inventory.XXXXXXXX)
case "$d" in /tmp/dot-isolated-gpu-inventory.*) ;; *) exit 9;; esac
docker() { sudo -n docker "$@"; }
own=${d##*/}
server="" worker="" network=""
cleanup() {
  local rc=$?
  trap - EXIT
  if [ -n "$worker" ]; then docker stop -t 15 "$worker" >/dev/null; docker rm -v "$worker" >/dev/null; fi
  if [ -n "$server" ]; then docker stop -t 20 "$server" >/dev/null; docker rm -v "$server" >/dev/null; fi
  if [ -n "$network" ]; then docker network rm "$network" >/dev/null; fi
  test -z "$(docker ps -aq --filter "label=gpustack.ai/gpu-inventory-pilot=$own")"
  test -z "$(docker network ls -q --filter "label=gpustack.ai/gpu-inventory-pilot=$own")"
  test -z "$(nvidia-smi -i "$indices" --query-compute-apps=pid --format=csv,noheader,nounits)"
  rm -rf -- "$d"
  echo EXACT_SERVER_PG_WORKER_PRIVATE_NETWORK_RECLAIMED
  exit "$rc"
}
trap cleanup EXIT
test "$(df -Pm / | awk 'NR==2{print $4}')" -gt 3400
mkdir -m700 -p "$d/server/install" "$d/worker" "$d/registration" "$d/empty"
cp "$here/probe-verified-router-preview.py" "$d/server/"
opt_source="${7:-}"
opt_receipt="${8:-}"
operator_exec_env=()
if [[ -n "$opt_source" || -n "$opt_receipt" ]]; then
  test -s "$opt_source" && test -s "$opt_receipt"
  cp "$opt_source" "$d/server/operator-source.tar"
  cp "$opt_receipt" "$d/server/engine-probe-receipt.json"
  operator_exec_env=(-e GPUSTACK_PD_OPERATOR_ENGINE_EVIDENCE_FILE=/state/operator-facts.json)
fi
echo "62a9920d8cd4d7adb492b28d31b0dc8ffe454de42e75495b1ac5e7e3f6c0f8cb  $locked_runner" | sha256sum -c
cp "$locked_runner" "$d/server/official-runner.whl"
[[ "$indices" =~ ^[0-9]+,[0-9]+,[0-9]+$ ]]
uuid_lines=$(nvidia-smi -i "$indices" --query-gpu=uuid --format=csv,noheader)
test "$(printf '%s\n' "$uuid_lines" | grep -Ec '^GPU-[0-9a-fA-F-]{36}$')" = 3
test "$(printf '%s\n' "$uuid_lines" | sort -u | wc -l)" = 3
uuids=$(printf '%s\n' "$uuid_lines" | paste -sd, -)
test -z "$(nvidia-smi -i "$indices" --query-compute-apps=pid --format=csv,noheader,nounits)"
printf '%s\n' "$uuid_lines" | sort > "$d/registration/expected-uuid"
network=$(docker network create --internal --driver bridge --label "gpustack.ai/gpu-inventory-pilot=$own" "$own")
test "$(docker network inspect --format '{{.Internal}} {{.Driver}}' "$network")" = "true bridge"
cat > "$d/server/boot.sh" <<'SCRIPT'
set -euo pipefail
umask 077
test -z "$(find /dev \( -name 'nvidia*' -o -name kfd -o -name dri -o -name infiniband -o -name 'rdma*' \) -print)"
test ! -e /var/run/docker.sock
export HOME=/state/home PYTHONPATH=/state/install PYTHONDONTWRITEBYTECODE=1 UV_CACHE_DIR=/state/uv
mkdir -m700 /state/home /state/pgsock /state/server /state/uv
echo '2b90f26b7b779817a6e5de894dc4cfbf748be3051af251bac06c13a79425b252  /receipt/gpustack-0.0.0-py3-none-any.whl' | sha256sum -c
uv pip install --offline --no-index --no-deps --target /state/install /receipt/gpustack-0.0.0-py3-none-any.whl
/qa/venv/bin/python -m zipfile -e /state/official-runner.whl /state/install
if [[ -s /state/operator-source.tar ]]; then
  tar -C /state/install -xf /state/operator-source.tar
  export GPUSTACK_PD_OPERATOR_ENGINE_EVIDENCE_FILE=/state/operator-facts.json
fi
mkdir -p /state/install/gpustack/third_party/bin
cp -a /tools/. /state/install/gpustack/third_party/bin/
bin=/usr/lib/postgresql/17/bin
"$bin/initdb" --no-locale -A trust --username qa_native --pgdata /state/pg >/state/pg-init.log
"$bin/pg_ctl" -D /state/pg -o "-k /state/pgsock -p 55432 -h 127.0.0.1" -l /state/pg.log -w start
srv=''
trap 'if [ -n "$srv" ]; then kill "$srv" 2>/dev/null || true; fi; "$bin/pg_ctl" -D /state/pg -m fast -w stop; rm -f /state/bootstrap' EXIT
trap 'exit 0' TERM INT
PGHOST=/state/pgsock PGPORT=55432 PGUSER=qa_native /usr/bin/createdb native_private
/qa/venv/bin/python -c 'from secrets import token_hex; print("Z9!"+token_hex(28),end="")' > /state/bootstrap
ip=$(hostname -i | awk '{print $1}')
/qa/venv/bin/python /state/install/bin/gpustack start --port 55659 --api-port 55659 --advertise-address "$ip" --disable-worker --gateway-mode disabled --disable-metrics --disable-builtin-observability --disable-update-check --disable-usage-ingest --disable-tracing --data-dir /state/server --bootstrap-password "$(cat /state/bootstrap)" --database-url postgresql://qa_native@127.0.0.1:55432/native_private >/state/server.log 2>&1 &
srv=$!
/qa/venv/bin/python /state/probe-verified-router-preview.py seed
wait "$srv"
SCRIPT
cat > "$d/worker/boot.sh" <<'SCRIPT'
set -euo pipefail
test ! -e /var/run/docker.sock
test ! -e /dev/infiniband
test -r /model/Qwen3-0.6B/config.json
nvidia-smi --query-gpu=uuid --format=csv,noheader | sort | diff - /registration/expected-uuid
test -z "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader,nounits)"
echo EXACT_THREE_NVIDIA_UUIDS_VISIBLE_IN_NONPRIVILEGED_INVENTORY_ONLY_WORKER
export PYTHONPATH=/install PYTHONDONTWRITEBYTECODE=1 HOME=/state GPUSTACK_RUNTIME_DOCKER_HOST=unix:///no-docker/socket
export GPUSTACK_TOKEN=$(cat /registration/worker-token)
ip=$(hostname -i | awk '{print $1}')
exec /qa/venv/bin/python /install/bin/gpustack start --server-url http://server:55659 --worker-name scheduler-inventory-only --worker-ip "$ip" --worker-ifname eth0 --worker-port 55688 --proxy-mode worker --disable-metrics --disable-update-check --disable-tracing --data-dir /state/worker
SCRIPT
common=(--pull never --runtime runc --network "$network" --read-only --cap-drop ALL --security-opt no-new-privileges --user "$(id -u):$(id -g)" --ipc private --cgroupns private --tmpfs /tmp:rw,nosuid,nodev,size=200m --label "gpustack.ai/gpu-inventory-pilot=$own" --cpus 2 --memory 5g -v "$frozen:/qa:ro" -v "$model_dir:/model/Qwen3-0.6B:ro" -v "$d/empty:/var/lib/gpustack:ro" --entrypoint /bin/bash)
server=$(docker create --name "$own-server" --network-alias server "${common[@]}" -e NVIDIA_VISIBLE_DEVICES=void -v "$d/server:/state" -v "$d/registration:/registration" -v "$receipt:/receipt:ro" -v "$tools:/tools:ro" "$image" /state/boot.sh)
worker=$(docker create --name "$own-worker" --network-alias worker "${common[@]}" --gpus "driver=nvidia,\"device=$uuids\"" -e NVIDIA_DRIVER_CAPABILITIES=utility -v "$d/worker:/state" -v "$d/registration:/registration:ro" -v "$d/server/install:/install:ro" "$image" /state/boot.sh)
docker inspect "$server" "$worker" | python3 -c '
import json,sys
server,worker=json.load(sys.stdin)
net=sys.argv[1]
uuids=sys.argv[2].split(",")
for item in (server,worker):
 h=item["HostConfig"]
 assert item["State"]["Status"]=="created" and item["State"]["Pid"]==0
 assert h["Runtime"]=="runc" and h["NetworkMode"]==net and not h["Privileged"]
 assert h["ReadonlyRootfs"] and h["CapDrop"]==["ALL"] and not h["CapAdd"]
 assert not h["PortBindings"] and not h["PublishAllPorts"] and not h["Devices"]
 assert all("/docker.sock" not in mount["Destination"] for mount in item["Mounts"])
assert not server["HostConfig"]["DeviceRequests"]
d,=worker["HostConfig"]["DeviceRequests"]
assert set(d["DeviceIDs"])==set(uuids) and len(d["DeviceIDs"])==3 and d["Count"]==0 and d["Driver"]=="nvidia" and d["Capabilities"]==[["gpu"]]
' "$network" "$uuids"
docker start "$server" >/dev/null
for _ in $(seq 1 120); do [ -s "$d/registration/scope.json" ] && break; sleep 1; done
test -s "$d/registration/worker-token"
docker start "$worker" >/dev/null
docker exec -e PYTHONPATH=/state/install "${operator_exec_env[@]}" "$server" /qa/venv/bin/python /state/probe-verified-router-preview.py verify
docker logs "$worker" 2>&1 | grep -Fx EXACT_THREE_NVIDIA_UUIDS_VISIBLE_IN_NONPRIVILEGED_INVENTORY_ONLY_WORKER
