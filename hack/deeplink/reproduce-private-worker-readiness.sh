#!/usr/bin/env bash
# Dedicated isolated normal Server, PostgreSQL, CPU Worker and HTTP peer.
set -euo pipefail
umask 077
frozen="${1:?frozen venv}"
receipt="${2:?reviewed product wheel directory}"
tools="${3:?reviewed worker tools}"
locked_runner="$4"
model_dir="${5:-}"
review_mount=() review_env=()
if [[ -n "$model_dir" ]]; then
  test -f "$model_dir/test-model.gguf" && test ! -L "$model_dir/test-model.gguf"
  review_mount=(-v "$model_dir:/review-model:ro")
  review_env=(-e GPUSTACK_REVIEW_CPU_ZERO_REPLICA=1)
fi
here=$(cd "$(dirname "$0")" && pwd)
image=sha256:a7c450c4d1b7a8578dc761b2377bbf6ce94c6c72db56f4867fd2b4e6c47016dd
d=$(mktemp -d /tmp/dot-private-proxy-cpu.XXXXXXXX)
case "$d" in /tmp/dot-private-proxy-cpu.*) ;; *) exit 9;; esac
docker() { sudo -n docker "$@"; }
own=${d##*/}
server="" worker="" role="" network=""
cleanup() {
  local rc=$?
  trap - EXIT
  if [ -n "$role" ]; then docker rm -fv "$role" >/dev/null; fi
  if [ -n "$worker" ]; then docker stop -t 15 "$worker" >/dev/null; docker rm -v "$worker" >/dev/null; fi
  if [ -n "$server" ]; then docker stop -t 20 "$server" >/dev/null; docker rm -v "$server" >/dev/null; fi
  if [ -n "$network" ]; then docker network rm "$network" >/dev/null; fi
  test -z "$(docker ps -aq --filter "label=gpustack.ai/gpu-inventory-pilot=$own")"
  test -z "$(docker network ls -q --filter "label=gpustack.ai/gpu-inventory-pilot=$own")"
  rm -rf -- "$d"
  echo EXACT_SERVER_PG_WORKER_PRIVATE_NETWORK_RECLAIMED
  exit "$rc"
}
trap cleanup EXIT
test "$(df -Pm / | awk 'NR==2{print $4}')" -gt 4700
mkdir -m700 -p "$d/server/install" "$d/worker" "$d/registration" "$d/empty"
cp "$here/probe-private-worker-readiness.py" "$d/server/"
echo "62a9920d8cd4d7adb492b28d31b0dc8ffe454de42e75495b1ac5e7e3f6c0f8cb  $locked_runner" | sha256sum -c
cp "$locked_runner" "$d/server/official-runner.whl"
cp "$here/full.tar" "$d/server/operator-source.tar"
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
/qa/venv/bin/python /state/probe-private-worker-readiness.py seed
wait "$srv"
SCRIPT
cat > "$d/worker/boot.sh" <<'SCRIPT'
set -euo pipefail
test ! -e /var/run/docker.sock
test ! -e /dev/infiniband
test -z "$(find /dev \( -name 'nvidia*' -o -name kfd -o -name dri -o -name infiniband -o -name 'rdma*' \) -print)"
echo PHYSICAL_CPU_NO_ACCELERATOR_NODES
export PYTHONPATH=/install PYTHONDONTWRITEBYTECODE=1 HOME=/state GPUSTACK_RUNTIME_DOCKER_HOST=unix:///no-docker/socket
export GPUSTACK_TOKEN=$(cat /registration/worker-token)
ip=$(hostname -i | awk '{print $1}')
exec /qa/venv/bin/python /install/bin/gpustack start --server-url http://server:55659 --worker-name scheduler-inventory-only --worker-ip "$ip" --worker-ifname eth0 --worker-port 55688 --proxy-mode worker --disable-metrics --disable-update-check --disable-tracing --data-dir /state/worker
SCRIPT
common=(--pull never --runtime runc --network "$network" --read-only --cap-drop ALL --security-opt no-new-privileges --user "$(id -u):$(id -g)" --ipc private --cgroupns private --tmpfs /tmp:rw,nosuid,nodev,size=200m --label "gpustack.ai/gpu-inventory-pilot=$own" --cpus 2 --memory 5g -v "$frozen:/qa:ro" -v "$d/empty:/var/lib/gpustack:ro" "${review_mount[@]}" --entrypoint /bin/bash)
server=$(docker create --name "$own-server" --network-alias server "${common[@]}" -e NVIDIA_VISIBLE_DEVICES=void -v "$d/server:/state" -v "$d/registration:/registration" -v "$receipt:/receipt:ro" -v "$tools:/tools:ro" "$image" /state/boot.sh)
worker=$(docker create --name "$own-worker" --network-alias worker "${common[@]}" -e NVIDIA_VISIBLE_DEVICES=void -v "$d/worker:/state" -v "$d/registration:/registration:ro" -v "$d/server/install:/install:ro" "$image" /state/boot.sh)
role=$(docker create --pull never --name "$own-cpu-http" --network "$network" --network-alias peer --runtime runc --read-only --cap-drop ALL --security-opt no-new-privileges --cgroupns private --ipc private --user 65534:65534 --cpus .25 --memory 100m -e NVIDIA_VISIBLE_DEVICES=void --label "gpustack.ai/gpu-inventory-pilot=$own" --entrypoint /usr/local/bin/python sha256:723f5e668f1236dad0dddf33cafd94cf6761ae91d42885cc04213133fb41d6d9 -u -c 'from pathlib import Path; assert not any(p.name.startswith(("nvidia","dri","kfd","infiniband")) for p in Path("/dev").iterdir()); from http.server import HTTPServer,BaseHTTPRequestHandler; exec("class H(BaseHTTPRequestHandler):\n def do_GET(self):\n  self.send_response(200); self.end_headers(); self.wfile.write(b\"owned-cpu-http-only\")"); HTTPServer(("0.0.0.0", 8787), H).serve_forever()')
docker inspect "$server" "$worker" "$role" | python3 -c '
import json,sys
for item in json.load(sys.stdin):
 h=item["HostConfig"]
 assert item["State"]["Status"]=="created" and item["State"]["Pid"]==0
 assert h["Runtime"]=="runc" and h["NetworkMode"]==sys.argv[1] and not h["Privileged"]
 assert h["ReadonlyRootfs"] and h["CapDrop"]==["ALL"] and not h["CapAdd"]
 assert not h["PortBindings"] and not h["PublishAllPorts"] and not h["Devices"]
 assert not h["DeviceRequests"]
 assert all("/docker.sock" not in mount["Destination"] for mount in item["Mounts"])
' "$network"
docker start "$role" >/dev/null
docker start "$server" >/dev/null
for _ in $(seq 1 120); do [ -s "$d/registration/scope.json" ] && break; sleep 1; done
test -s "$d/registration/worker-token"
test "$(df -Pm / | awk 'NR==2{print $4}')" -gt 4400
docker start "$worker" >/dev/null
docker exec -e PYTHONPATH=/state/install "${review_env[@]}" "$server" /qa/venv/bin/python /state/probe-private-worker-readiness.py verify
docker logs "$worker" 2>&1 | grep -Fx PHYSICAL_CPU_NO_ACCELERATOR_NODES
