#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
work=$(mktemp -d /tmp/ws-usage-journal.XXXXXXXX)
socket="$work/pgsock"
db="$work/pgdata"
log="$work/db.log"
bin=${WORKSPACE_PG_BIN:-/usr/lib/postgresql/17/bin}
owner=$(id -un)
prefix=()
share=()
if test -n "${WORKSPACE_PG_SHARE:-}"; then share=(-L "$WORKSPACE_PG_SHARE"); fi
mkdir -m 0700 "$socket"
if test "$(id -u)" = 0; then
  test "${WORKSPACE_USAGE_ISOLATED_CONTAINER:-}" = 1
  owner=postgres
  chown postgres:postgres "$work" "$socket"
  prefix=(runuser -u postgres --)
fi
ctl=("${prefix[@]}" "$bin/pg_ctl" -D "$db")
finish() {
  rc=$?
  trap - EXIT
  if test -s "$db/postmaster.pid"; then
    if ! "${ctl[@]}" -m immediate -w -t 12 stop >/dev/null; then
      printf 'ERROR owned PostgreSQL did not stop\n' >&2
      exit 70
    fi
  fi
  test ! -s "$db/postmaster.pid"
  if test "$rc" -ne 0 && test -e "$log"; then tail -12 "$log" >&2; fi
  rm -r -- "$work"
  printf 'CHECK disposable PostgreSQL stopped and temporary data removed\n'
  exit "$rc"
}
trap finish EXIT
"${prefix[@]}" "$bin/initdb" -D "$db" "${share[@]}" -A peer --no-locale --encoding=UTF8 --no-instructions >/dev/null
opts="-c listen_addresses='' -c unix_socket_directories=$socket -c unix_socket_permissions=0700 -c fsync=on -c synchronous_commit=on"
start() { "${ctl[@]}" -l "$log" -o "$opts" -w -t 12 start >/dev/null; }
start
p=("${prefix[@]}" "$bin/psql" -X -v ON_ERROR_STOP=1 -h "$socket" -U "$owner")
"${p[@]}" -d postgres -c 'CREATE ROLE workspace_usage_fixture_writer NOLOGIN;' >/dev/null
"${p[@]}" -d postgres -c 'CREATE DATABASE workspace_usage_fixture;' >/dev/null
"${p[@]}" -d workspace_usage_fixture < "$root/overlay/docs/design/workspace-usage-journal-pilot.sql" >/dev/null
"${p[@]}" -d workspace_usage_fixture <<'SQL' >/dev/null
REVOKE ALL ON SCHEMA workspace_usage_pilot FROM PUBLIC;
GRANT USAGE ON SCHEMA workspace_usage_pilot TO workspace_usage_fixture_writer;
GRANT INSERT, SELECT ON ALL TABLES IN SCHEMA workspace_usage_pilot TO workspace_usage_fixture_writer;
SQL
"${p[@]}" -d workspace_usage_fixture -Atc "select 'CHECK PostgreSQL ' || current_setting('server_version') || ', Unix only=' || (current_setting('listen_addresses') = '')::text || ', fsync=' || current_setting('fsync') || ', synchronous_commit=' || current_setting('synchronous_commit');"
export WORKSPACE_USAGE_PILOT_SOCKET="$socket" WORKSPACE_USAGE_PILOT_USER="$owner"
python=${WORKSPACE_USAGE_PYTHON:-python3}
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$root/overlay:$root/overlay/tests/server${WORKSPACE_EXTRA_PYTHONPATH:+:$WORKSPACE_EXTRA_PYTHONPATH}"
if test "$(id -u)" = 0; then
  # This runner starts only a private database in a network-none container.
  # The actual Python suite uses peer identity postgres, then SET ROLE to
  # the insert/select-only fixture writer for all DB connections.
  test -r "$root/overlay/gpustack/server/workspace_usage_journal.py"
fi
invoke=("${prefix[@]}" "$python" -P)
"${invoke[@]}" "$root/overlay/tests/server/test_workspace_usage_journal_pg.py"
for phase in reserve engine outcome; do
  rc=0
  "${invoke[@]}" "$root/runner/verify_restart.py" "lose-$phase" || rc=$?
  test "$rc" = 77
  old=$(sed -n '1p' "$db/postmaster.pid")
  "${ctl[@]}" -m immediate -w -t 12 stop >/dev/null
  start
  test "$(sed -n '1p' "$db/postmaster.pid")" != "$old"
  "${invoke[@]}" "$root/runner/verify_restart.py" "check-$phase"
done
grep -q 'was interrupted' "$log"
printf 'CHECK crash recovery observed after three immediate server stops\n'
