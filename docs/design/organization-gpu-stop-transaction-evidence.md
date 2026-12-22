# GPU quota stop transaction review

The normal Server and Worker do not call the new release primitive. The
candidate does not start scheduling, authorize newly issued launches,
activate quota, or expose any new HTTP surface. Ordinary stopping does
not change eligibility or GPU quota. Protected prelaunch already uses
the existing private review boundary, and now refuses freshly frozen
leases while holding the same lease lock. A preceding preflight does not
become a durable permit; any in-flight runtime create must be fenced by a
future trusted runtime adapter before accounting can ever be released.

On 227 a private PostgreSQL 17 container (disconnected network, explicit
runc, no GPU/RDMA devices or runtime socket), using the checked-in replay
probe and synthetic runtime data, verified:

- Three-member P/P/D concurrent freeze returns one durable fence;
- Bytes remain held and the protected prelaunch fence is visible;
- Missing, partial, stale epoch, stale fence and a newly appearing
  unmatched object do not release bytes;
- Concurrent valid synthetic closure releases once and replays without
  changing receipts; forced rollback leaves both rows incomplete;
- The second organization's independently reserved cohort is unaffected.

The database and container were removed. Test log SHA-256:
`f10e0d5afb69cd1d4804b11ce1199a051c5a59ddf964c3a771f7dd0970747175`.

This does not verify live driver absence, create/stop races at a runtime,
durable launch-journal coverage, or real GPU deployment. The absent
production authority must first prove both a closed local create fence
and complete per-object absence under the current enrolled Worker epochs.
Generic lifecycle state is never the evidence producer.
