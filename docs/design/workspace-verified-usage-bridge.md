# Verified workspace usage bridge (private review only)

This is not registered in the existing browser lab, dedicated workspace ingress,
ordinary application, or enterprise app. It is disabled unless the builder
supplies an explicit journal, installation UUID, fixed invocation-contract ID,
and three different, provisioned keys. It is not quota admission or billing.

An internal trusted caller has to resolve a real authenticated organization actor,
canonical route owner, and qualified worker first. It may then issue a short-lived
signed operation for that exact actor, consumer, route, model alias, expected engine
model and text under the fixed invocation contract. The operation grant is never
parsed from an HTTP header or browser body here. Admission validates the grant
and rechecks that exact attempt before reserving. If a commit result is unknown,
no worker is opened. A replay uses a fresh per-attempt ID; the original committed
reservation wins and no second worker runs. There is no replay of model text or
usage to the caller, and no retry or fallback. Grant expiry bounds new admission,
not the duration of an already admitted stream. The embedding must atomically
version its actual worker request contract (fixed profile, parameters and
representation) with the supplied invocation-contract ID.

The stream projector only invokes its internal observer after verified original
usage, valid terminal frames, normal worker EOF and successful transport closure.
Only an HMAC of the bounded raw stream evidence, immutable attempt binding, known
original counters and the finish reason is stored. A normalized UI frame,
estimated counters, raw prompt, response text, upstream completion ID, raw
digest, model URL and credentials are not persisted. Unknown cached input is
not changed to zero. Engine completion is independent of a subsequent scope
decision. Recheck authorization after the observer, immediately before the
visible completion. An early revoke, invalid terminal or truncated stream may
leave engine usage unknown; this code does not drain or fabricate it.

The response records the server transport outcome only after ASGI accepted that
response's final body. An ambiguous or interrupted send may leave no outcome;
it is not browser acknowledgement and must not be inferred to be successful.
A failure storing the send outcome cannot retract an already accepted frame.
A separate verified engine record is required before a successful send outcome.
These two records do not claim billing or end-to-end exactly-once HTTP delivery.

The optional synchronous driver's transactions run on bounded asynchronous
slots; a timed-out thread continues to occupy its slot until it exits, which
prevents a retry from opening a new worker or flooding that pool. An operator
must provide real database connect/statement/lock deadlines, least privilege,
a stable installation realm and secret rotation / drain policy. Missing issuer,
operator bootstrap, durable operation-grant handoff, organization quotas,
multi-process lease recovery, real browser cutover and production observation
are deployment blockers, not implied by this review fixture.

The review tests exercise raw SSE and the actual ASGI response with synthetic
workers. In the separate isolated PostgreSQL fixture, check both engine and
transport from an independent connection, then reopen the journal client and
exercise the same operation again. Neither fixture registers a public route.
