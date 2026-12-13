# Workspace usage journal pilot (review only)

This prototype applies only to authenticated organization text chat. It is not
registered in either ingress, does not run on service startup, and does not write
to GPUStack's existing usage or billing tables or enforce quotas.

One operation belongs to the immutable authenticated actor and consuming
organization under an installation namespace. The route ID and owning
organization are recorded separately. New dispatch requires the explicit
`created` result of a successfully acknowledged reservation; a repeat cannot
start a second dispatch, even if it proposes a different placement. The active
worker/model/instance/cluster binding on the original reservation is immutable.
Missing acknowledgement of the reservation is not permission to retry on a
different worker. Pending reservations require independent reconciliation.

Only an internal observer with the exact attempt and complete raw engine evidence
may build an engine observation. Counts are original nonzero prompt/output and
consistent total; absent cached tokens stay SQL NULL and are not rendered as
zero. Terminal and transport outcomes are separate. A withheld or incomplete
answer can have no proven count; this is not zero. A later trustworthy engine
observation can be reconciled without changing the earlier transport outcome.
Server send acceptance is not browser delivery. Existing stream code still
constructs a receipt after its terminal send and does not call this journal.
Integration must use complete original worker evidence and normal EOF before
advertising a successful end; never convert normalized usage into evidence.

The eventual trusted adapter must derive the request and evidence MACs with
domain-separated, provisioned keys and bind them to their exact authorized
operation, original attempt and payload or wire digest. Do not take these MACs
or any authority from the browser. No prompt, response content, raw digest,
username, API key or worker URL belongs in the database. Changes in key
version, retention, reconciliation and deletion require design review; this
pilot does not expose reads or permit a cross-tenant SQL credential.

Provision `workspace-usage-journal-pilot.sql` only in a fresh private test database
with a separate schema owner. The application test role gets only schema USAGE
and SELECT/INSERT. Isolation across actors is enforced by trusted application
scope, not by handing that credential to users. A fresh non-autocommit connection
uses READ COMMITTED for each operation. INSERT conflict and replay read are
separate statements so a racing winner is visible. An ambiguous DB commit must
be reconciled across new connections, never converted to success or retried as a
new attempt. Store states, operator connection deadlines, production-grade key
management, receipt liveness, backup/restore, and the actual ASGI/engine
transport bridge remain separate gates.

The optional PostgreSQL tests are only for a fresh, peer-authenticated Unix-only
fixture. They use synthetic data, two physical DB connections, exact readback
and commit-before-return process exit followed by an actual DB crash-restart.
This is not a billing implementation, migration, an organization quota,
evidence of a real user request, or a deployment instruction.

## Reproduce in a disposable workspace

Use an unprivileged user with Python 3.11+, the project's psycopg2 dependency,
and PostgreSQL 17 client and server binaries. The fixture creates its own
database, listens only on a fresh Unix socket, and restarts or removes only that
database. Do not redirect its connection to any existing instance.

From the review checkout:

```sh
d=$(mktemp -d)
for f in \
  gpustack/server/workspace_usage_journal.py \
  docs/design/workspace-usage-journal-pilot.sql \
  tests/server/test_workspace_usage_journal_pg.py; do
  install -D -m 600 "$f" "$d/overlay/$f"
done
touch "$d/overlay/gpustack/__init__.py" "$d/overlay/gpustack/server/__init__.py"
for f in run_private.sh verify_restart.py; do
  install -D -m 600 "tests/fixtures/workspace_usage_journal/$f" "$d/runner/$f"
done
# Set WORKSPACE_PG_BIN if the PostgreSQL binaries are not in the Debian/Ubuntu path.
# Set WORKSPACE_USAGE_PYTHON to your project virtual environment's Python if needed.
bash "$d/runner/run_private.sh"
```
