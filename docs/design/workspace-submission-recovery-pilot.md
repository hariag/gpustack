# Workspace submission recovery (isolated review only)

This follows the private verified-usage bridge. Nothing is mounted in a
default, OSS, enterprise, or existing workspace router. Do not install the
pilot SQL against a real deployment database. This is not quota, billing, a
customer receipt, or exactly-once HTTP delivery.

1. A trusted authenticated route authorizer checks the current actor, consuming
   organization, canonical route, route owner and operator-selected invocation
   contract. Prepare saves a new opaque server reference before the model call,
   without a prompt or worker selection. A lost prepare response can leave an
   unused row but cannot start inference. A transactional scope-local cap keeps
   repeated prepares bounded; an operator-owned retention policy is needed.
2. The runtime never treats that reference as a bearer secret. Submission
   redeems it under the exact current scope and route against the same durable
   journal. The private signed grant stays server-side, with the same stable
   operation UUID; the actual prompt becomes an immutable HMAC at the original
   atomic reservation. A second process may validate the same operation but
   cannot start another worker if it did not win the committed reservation.
   An unknown commit result is never dispatch permission. We do not elect a new
   worker for an orphaned reservation and we do not stitch streams.
3. A separate status call reauthenticates before scoped lookup, verifies fresh
   canonical visibility before returning, and cannot select or open a worker.
   It returns either `execution_unconfirmed` or `engine_confirmed`; no raw
   text, token counters, identity or ASGI status are serialized. Confirmation is
   not browser delivery. Denials for unknown, other actors, revoked access and
   expired references must be indistinguishable at any future HTTP endpoint.
4. A future browser integration must retain just the non-authoritative
   reference, scoped to its live organization and identity, before submitting.
   On refresh or response loss, check status alone. Do not implicitly POST,
   retry another route, replay text, or turn missing proof into zero. Explicitly
   requesting another run forms a new reference even with identical text.

Use the same isolated PostgreSQL database and stable provisioned namespace and
HMAC keys for all opted-in processes. The existing journal SQL must precede the
submission table SQL. Give the isolated application role only necessary
schema/tables with bounded statements, locks and connection times; this pilot
does not assert PostgreSQL RLS or operator security. Use a separate connection
to collect a receipt; do not use the worker/ASGI log alone.

Acceptance must exercise actual process loss after durable reserved intent and
after real engine receipt, alongside genuine commit-ack loss. The following
controls remain separate: matching original reference status, same-reference
resubmission (must not dispatch), explicit new run, other actor in the same
org, same actor switched org, and revocation. The work still needs the supported
explicit HTTPS route adapter, UI persistence/current-scope UX, native Chrome
after process restart, operator bootstrap/retention and migration policy.

In the isolated two-process acceptance, losing the first process before any
worker opened left one reservation and no verified usage. Losing it after an
actual terminal result preserved one engine receipt without a completion
received by the test client. Simulated loss of the reserve commit acknowledgement
did not open a worker. Inspecting or retrying these references opened zero new
jobs. A separate explicit run opened one additional real CPU worker job.
Cross-organization, other-member, missing-reference and real owner revocation
controls were denied. The test client was HTTP over private TLS, not Chrome;
public route registration and browser retention behavior are not covered.
See tests/fixtures/workspace_submission_recovery for the disposable fixture.
