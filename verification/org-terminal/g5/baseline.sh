#!/usr/bin/env bash
set -euo pipefail
export HOME=/state/home PYTHONPATH=/state/install PYTHONDONTWRITEBYTECODE=1
mkdir -m 700 "$HOME" /state/install /state/pgsock /state/appstate
uv pip install --offline --no-index --no-deps --target /state/install /receipt/tokenflash-0.0.0-py3-none-any.whl
cp /g4/candidate/tokenflash/api/*.py /state/install/tokenflash/api/
cp /g4/candidate/tokenflash/server/*.py /state/install/tokenflash/server/
for d in api server websocket_proxy; do cp /job/tokenflash/$d/*.py /state/install/tokenflash/$d/; done
bin=/usr/lib/postgresql/17/bin
"$bin/initdb" --no-locale -A trust --username qa_local --pgdata /state/pg >/state/init.log
"$bin/pg_ctl" -D /state/pg -o "-k /state/pgsock -p 55432 -h 127.0.0.1" -l /state/pg.log -w start
api=''
stop_app(){ if test -n "$api"; then kill "$api" 2>/dev/null || true; wait "$api" || true; api=""; fi; }
clean(){ stop_app; "$bin/pg_ctl" -D /state/pg -m fast -w stop; }
trap clean EXIT
PGHOST=/state/pgsock PGPORT=55432 PGUSER=qa_local /usr/bin/createdb pair_cli
export TOKENFLASH_BOOTSTRAP_PASSWORD G4_USERS_PASSWORD
G4_USERS_PASSWORD=$(/qa/venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(30)+"aB8!")')
TOKENFLASH_BOOTSTRAP_PASSWORD=$(/qa/venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(35)+"aG8!")')
cd /tmp
/qa/venv/bin/python /state/install/bin/tokenflash start --port 55659 --api-port 55659 --advertise-address 127.0.0.1 --disable-worker --gateway-mode disabled --disable-metrics --disable-builtin-observability --disable-update-check --disable-usage-ingest --disable-tracing --data-dir /state/appstate --database-url postgresql://qa_local@127.0.0.1:55432/pair_cli >/state/app-seed.log 2>&1 & api=$!
export PAIR_API_PID="$api"
/qa/venv/bin/python /fixed/probe.py seed
stop_app
/qa/venv/bin/python /job/live.py
