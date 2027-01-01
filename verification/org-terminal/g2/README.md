# G2: native route identity handoff (default closed)

The existing native inference router and authentication dependencies are used.
No HTTP endpoint, auth bypass, auto-enrollment, or deployment setting has been
added. A private in-process review policy enrolls explicit catalog route IDs
only. Do not set that policy outside a disposable, gateway-disabled app.
Enrolled requests yield a server-created identity (operation, authenticated
actor, consumer organization, catalog route ID/owner) but stop before worker
I/O: this is neither inference acceptance nor attested usage. An unconfigured
or unenrolled request follows the old path. Internal service paths are not
enrolled by this native review, and no gateway policy is claimed.

## Isolated live check

Use an isolated CPU-only application container, no ingress/production DB or
credentials. Start a fresh PostgreSQL 17.12 database on isolated loopback, and
install TokenFlash including the review code at `/state/install`; provide a fresh
`/state` with its contents accessible only to the disposable app user. Use
short-lived generated `TOKENFLASH_BOOTSTRAP_PASSWORD` and `G2_USERS_PASSWORD`.
Use the same isolated database/installation for both phases.

1. Start `python launch.py start` using the ordinary TokenFlash CLI flags:
   loopback port 55659, gateway disabled, worker/telemetry disabled and fresh
   data dir. `launch.py` is only a test harness and alters no credential or
   tenant resolution. It uses the ordinary app factory.
2. Set `PAIR_API_PID` to the isolated app PID, run `python probe.py catalog`.
   It creates two real local users and organizations with the same route name
   through native HTTP. The default-off request follows the stock unavailable
   path; then the probe writes the enrollment ID fixture file to `/state`.
3. Stop and restart this same disposable app using the normal CLI flags and
   database. Set the current PID and run `python probe.py matrix`. The harness
   sets the private policy from the file and passively records actual accepted
   identities to a local fixture. All requests use the ordinary inference
   routes and normal login/key authentication.
4. Stop the app and database and discard the isolated state.

Expect `NATIVE_CHAT_CANONICAL_IDENTITY`. Proof is the named consumer/owner and
stable route ID from the actual dispatch boundary, including same-name routes,
native/legacy paths, still-valid B after true A revocation, and unique server
operation IDs. Normal authenticated API key ownership verified independently;
enrolled key traffic cannot use this keyless pilot. Direct enrolled
non-chat/missing-context/foreign/anonymous requests cannot mint chat identity.
Rename preserves scope and route ID. Disabled/default and unenrolled behavior
remains the stock handler. Both expected positive lab paths return 503 instead
of dialing until a trusted Worker prepare protocol is available. The test does
not generate model usage or claim end-to-end inference.

Next: preserve this identity into Worker-signed preparation of an exact
payload before capture of actual usage and single-writer PG settlement/detail.
