set -euo pipefail
umask 077
export HOME=/state/home PYTHONPATH=/src:/runner PYTHONDONTWRITEBYTECODE=1
mkdir -m 700 "$HOME" /state/pgsock /state/appstate
/qa/venv/bin/python - <<'PY'
import json, pathlib
from hack.deeplink.test_bw150_local_pd import fixtures
from hack.deeplink.test_bw150_native_launch import setup
p,*_=fixtures()
pathlib.Path("/state/policy.json").write_text(json.dumps([{"artifact":setup(p).model_dump(),"prefill_minimum_vram_bytes":1<<30,"decode_minimum_vram_bytes":1<<30}]))
PY
export GPUSTACK_DEEPLINK_BW150_REVIEW_POLICY_FILE=/state/policy.json
bin=/usr/lib/postgresql/17/bin
"$bin/initdb" --no-locale -A trust --username qa_local --pgdata /state/pg >/state/init.log
"$bin/pg_ctl" -D /state/pg -o "-k /state/pgsock -p 55432 -h 127.0.0.1" -l /state/pg.log -w start
api=
clean(){ if test -n "$api"; then kill "$api" 2>/dev/null || true; wait "$api" || true; fi; "$bin/pg_ctl" -D /state/pg -m fast -w stop; rm -f /state/policy.json; }
trap clean EXIT
PGHOST=/state/pgsock PGPORT=55432 PGUSER=qa_local /usr/bin/createdb native_http_fixture
export GPUSTACK_BOOTSTRAP_PASSWORD
GPUSTACK_BOOTSTRAP_PASSWORD=$(/qa/venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(35)+"aG8!")')
cd /tmp
/qa/venv/bin/python -m gpustack.main start --port 55659 --api-port 55659 --advertise-address 127.0.0.1 --disable-worker --gateway-mode disabled --disable-metrics --disable-builtin-observability --disable-update-check --disable-usage-ingest --disable-tracing --data-dir /state/appstate --database-url postgresql://qa_local@127.0.0.1:55432/native_http_fixture >/state/app.log 2>&1 & api=$!
/qa/venv/bin/python /state/probe.py
