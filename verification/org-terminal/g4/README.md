# G4: single-writer native usage detail projection

Isolated and default closed. There are no new HTTP routes, feature flags,
migrations, production writes or billing outputs. This is a real storage and
standard audit-reader test, not yet an authenticated native chat-to-remote
TokenFlash Worker demonstration. Model/instance/worker dispatch identity and the
authorization callback for the local CPU call are test fixtures. Users,
organizations, route grants, review visibility and membership revocation use
the normal app routes and actual login cookies. The Worker response body and
usage come from a real local Qwen CPU engine, never an invented reply.

The terminal journal already ties a successful response to an opened exact
operation, expected Worker target, prepared payload and upper bound. The
projection locks this record, reconciles in the same transaction that inserts
one real `model_usage_details` row, and then commits the global private
operation→detail marker. An existing marker returns the same detail ID without
applying an extra refund or inserting again. An old unmarked reconciliation is
not adopted. Failed insertion rolls back both SQL writes and quota
reconciliation; the committed journal remains available to retry. An
ambiguous database outcome must not redispatch. Historic details may later be
archived; the independent marker must persist for the pilot replay window.

Details inherit the server-bound consumer/actor/route/model IDs, actual token
counts, original validated upstream ID and server-recorded terminal time.
Unknown ingress path/method and latency are null, not copied from a downstream
endpoint or guessed. No prompt or response content is stored. This dedicated
projection must be the only native detail writer for any future enabled
protected request. Do not enable it with the competing ordinary middleware,
add a uniqueness constraint to global request IDs, or use it to turn on
rollups, billing, or a public quota endpoint.

## Reproduce on a private CPU environment

Install the exact TokenFlash review package with these three modules loaded,
PostgreSQL 17.12 on loopback port 55432 (fresh database `pair_cli`, disposable
user `qa_local`, local socket `/state/pgsock`, data `/state/pg`), llama.cpp
b10362 at `/engine` and Qwen GGUF at `/model.gguf`, both read-only. Use a fresh
writable `/state` owned by the disposable user and no published ports, GPU,
enterprise credentials or production target. The fixture executes a PostgreSQL
CHECK change and immediate restart; **never point it at a real database**.

1. Start a normal TokenFlash Server on loopback port 55659 against the disposable
   PostgreSQL, with gateway, Worker, usage ingest and unrelated services off.
   Use generated local bootstrap credentials in `TOKENFLASH_BOOTSTRAP_PASSWORD`
   and a generated `G4_USERS_PASSWORD`. Set `PAIR_API_PID` to this process.
2. Run `python probe.py seed`. This uses actual API logins, standard users,
   organization/member/owner operations and model-route grant writes. Stop
   only this test Server; leave its database running.
3. Run `python project.py`. It creates the private pilot metadata, obtains an
   exact real CPU terminal receipt, opens a PostgreSQL transaction, forces a
   native detail INSERT failure via a temporary CHECK, and validates atomic
   rollback. It then runs five simultaneous retries and requires exactly one
   write and four replays. Next it immediately restarts only the test database
   and requires fresh connections and no additional write.
4. Restart the same isolated Server, set its new `PAIR_API_PID`, and run
   `python probe.py audit`. Normal authenticated `/v2/usage/details` must
   expose exactly one ID with the real input/output totals to the consumer
   Owner; the producer Owner and ordinary Member cannot read it. Official
   membership revocation leaves the historical consumer-owned receipt readable
   to its Owner and inaccessible to the removed Member. Stop the app/PG.

The reference CPU run recorded 22 input + 3 output = 25, held 54 before proof,
one native detail insertion and 4 concurrent replays. No remote vLLM or
standard Worker identity is represented by this particular fixture.

Evidence from the isolated stage: combined CPU + PostgreSQL + native audit
verification log SHA256
`92c66cc6bf85db86c58eb1091dc5f0e04557d662aa99ce738aeb9453c2b07657`;
PostgreSQL recovery log SHA256
`a5ac48fb5c4f568f0fbfb2782bbdf725a97eae84b930635cac30d4904d74c9bc`;
llama.cpp Worker-side native log SHA256
`b6e80c253d9ea26bd670ee9991366410f1204f5704c08bcd14f4065b422a9a01`.
The preceding independent journal regression retained 19 passing tests, with
one duplicate prior CPU/WAL case intentionally not repeated.
