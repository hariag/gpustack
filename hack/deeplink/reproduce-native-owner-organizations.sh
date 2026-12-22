#!/usr/bin/env bash
# Official standalone native Server/Pg/Worker, no model role deployment.
set -euo pipefail
umask 077
image="${1:?locally installed management base image}"
frozen=$(realpath -e "${2:?read-only audited frozen venv root}")
receipt=$(realpath -e "${3:?directory with exact API Server wheel}")
tools=$(realpath -e "${4:?audited offline Worker dependency tools directory}")
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
test "$(id -u)" -gt 0
docker image inspect "$image" >/dev/null
test -x "$tools/gguf-parser/gguf-parser"
echo "20d4d262911d79622a953f5ac2b65b1975a3dfe45240352a9b54f19c4a025203  $tools/gguf-parser/gguf-parser" | sha256sum -c
out=$(mktemp -d "${TMPDIR:-/tmp}/gpustack-native-organization.XXXXXXXX")
echo "Private evidence directory: $out"
cp "$repo/hack/deeplink/probe-native-owner-organizations.py" "$out/"
cat > "$out/boot.sh" <<'BOOT'
set -euo pipefail
umask 077
test -z "$(find /dev \( -name 'nvidia*' -o -name kfd -o -name dri -o -name infiniband -o -name 'rdma*' \) -print)"
test ! -e /var/run/docker.sock
echo STRICT_RUNC_NO_DEVICES_NO_DOCKER_SOCKET
export HOME=/state/home PYTHONPATH=/state/install PYTHONDONTWRITEBYTECODE=1 UV_CACHE_DIR=/state/uv
mkdir -m700 "$HOME" /state/install /state/pgsock /state/server /state/worker "$UV_CACHE_DIR"
echo '2b90f26b7b779817a6e5de894dc4cfbf748be3051af251bac06c13a79425b252  /receipt/gpustack-0.0.0-py3-none-any.whl' | sha256sum -c
uv pip install --offline --no-index --no-deps --target /state/install /receipt/gpustack-0.0.0-py3-none-any.whl
mkdir -p /state/install/gpustack/third_party/bin
cp -a /tools/. /state/install/gpustack/third_party/bin/
bin=/usr/lib/postgresql/17/bin
"$bin/initdb" --no-locale -A trust --username qa_native --pgdata /state/pg >/state/pg-init.log
"$bin/pg_ctl" -D /state/pg -o "-k /state/pgsock -p 55432 -h 127.0.0.1" -l /state/pg.log -w start
srv=''
cleanup(){
    rc=$?
    trap - EXIT
    if [ -n "$srv" ] && kill -0 "$srv" 2>/dev/null; then
        kill "$srv"
        wait "$srv" || true
    fi
    "$bin/pg_ctl" -D /state/pg -m fast -w stop
    rm -f /state/bootstrap
    echo ISOLATED_SERVER_AND_PG_STOPPED
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT HUP TERM
PGHOST=/state/pgsock PGPORT=55432 PGUSER=qa_native /usr/bin/createdb native_private
/qa/venv/bin/python -c 'from secrets import token_hex; print("Z9!"+token_hex(28),end="")' >/state/bootstrap
/qa/venv/bin/python /state/install/bin/gpustack start \
  --port 55659 --api-port 55659 --advertise-address 127.0.0.1 --disable-worker \
  --gateway-mode disabled --disable-metrics --disable-builtin-observability \
  --disable-update-check --disable-usage-ingest --disable-tracing --data-dir /state/server \
  --bootstrap-password "$(cat /state/bootstrap)" \
  --database-url postgresql://qa_native@127.0.0.1:55432/native_private >/state/server.log 2>&1 &
srv=$!
/qa/venv/bin/python /state/probe-native-owner-organizations.py
BOOT
docker run --rm --pull=never --runtime=runc --network none --read-only \
 --cap-drop ALL --security-opt no-new-privileges --cpus 2 --memory 5g \
 --user "$(id -u):$(id -g)" --tmpfs /tmp:rw,nosuid,nodev,size=200m \
 -v "$out:/state" -v "$frozen:/qa:ro" -v "$receipt:/receipt:ro" -v "$tools:/tools:ro" \
 --entrypoint /usr/bin/timeout "$image" -k 10 200 /bin/bash /state/boot.sh | tee "$out/result.log"
sha256sum "$out/result.log"
