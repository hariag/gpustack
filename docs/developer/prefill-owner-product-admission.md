# Optional request-level Prefill cache admission

This candidate is based on GPUStack main `1763f99094ba5bc82ccbfd8e2cbe5bb0e914f071`.
With no runtime provider installed on the server app, nothing changes.
There is no environment switch, public endpoint, worker command, bearer
credential override, or file-based product control protocol. Only an
operator-supplied backend object rooted in the trusted server configuration
can opt in. The existing router, user authorization, error mapping and
disconnect cancellation remain the owners of the normal standard route.

For a single non-streaming native POST completion, after the real
`model_allowed_for_user` check and ordinary route/target selection, the
optional adapter verifies existing tenant membership using
`resolve_tenant_context`, then uses one organization, model ID, selected
router group/spec digest, and current ready Worker rows. It excludes
personal/admin-All, cross-tenant grants, overrides, internal worker
benchmark callers, unknown cohort, streaming/chat/batched/input params,
and unready or stale worker records. Unsupported input uses the original
request without changing its body or credentials. Enabling an adapter
does not grant model or gateway access.

The provider interface uses a server-generated attempt and exact input
token IDs. It holds one authorized native reservation, rechecks a live
owner generation, resumes that same native request only once, then checks
the actual rank-aggregated receipt for that attempt, owner, worker launch,
native ID and reservation. Only then may the provider use the independent
authenticated transport and return the ordinary worker response. Before
starting Prefill, confirmed unsupported/no-cache may fall back after
release. Cancellation uses the existing native disconnect watcher; a
timed-out provider must release/fence partial state and must not turn an
uncertain attempt into a new normal request. After retained Prefill has
started, any missing/mismatched receipt fails the request; it is never
replayed unguarded to the original router.

The provider must independently verify:
- Current DB membership and authorization before taking a reservation and
  again at claim. Ordinary startup reports are only model deployment
  information, not request authority. Reuse certified worker management
  identity/transport, not IP, host names, arbitrary headers or request
  paths. Compare immutable model artifact, tokenizer, backend/KV layout,
  cluster, Worker identity and launch to compatible decode members.
- Actual owner generation and scheduler-native identity, including owner
  restarts that don't change GPUStack's model instance PID or restart
  counter. Missing binding is not a current cache hit.
- All real request transfer results for all expected GPU ranks, on the
  same lease; the provider does not construct its response from logs,
  inferred prefixes, Prometheus totals, or placement directories.
- Existing P/D transport receipt/identity, independently of LMCache
  retrieval; this is required before Decode especially for DLSlime.
- Bounded abort, no hidden requeue, asynchronous reaping across failures,
  and normal usage/tracing attribution for the selected request.

The 227 test used the real LMCache 0.5.8 Worker result hook under
[`f104320`](https://github.com/hariag/gpustack/commit/f1043205993c7c8d22faf3eeae67c151c10da26e)
and native DLRouter app under
[`83a8649`](https://github.com/hariag/DLRouter/commit/83a86492df3331c5287478e23acb67c538f17e3e).
Its private hold files and static tags are not a product provider.
This branch introduces the normal server-side adapter and a typed contract;
it does not add an engine-side dormant admission RPC or activate it through
a signed-in browser/Higress/GPUStack gateway. Standard `/token-auth`
cache and public gateway traffic are not changed in this iteration.

Next acceptance: configure a private provider that uses authenticated
Worker lifecycle + vLLM native hold/claim, deploy one scoped 2P1D with
current source, and send all requests through the normal inference API.
Check scoped and foreign users, owner/Worker restart around claim, cancel
before/during admit and after actual retrieve, hot A/B and cold branches,
real external-token/byte metrics and exact output, no double metering,
and the authenticated transport failure case. Without that provider this
candidate must remain disabled and cannot be considered end to end.

## Managed Worker lifecycle candidate

`ManagedPrefillOwner` uses the default fresh DB-registered Worker lookup
and existing Worker request transport. Private reserve/status/resume/release
require normal management authorization **and** the exact current Worker
Bearer credential, not the cluster bootstrap credential or user API key.
The server follows no redirects and verifies Worker UUID, system principal
and tenant. Use only the authenticated existing tunnel or a trusted
isolated management network; never expose Worker controls publicly.

The endpoint refreshes the assigned Prefill directly from the real Worker
management client (no cached instance) and binds Worker, organization,
model, group, spec, PID and restart count. The installed engine runtime
must verify request attempt, lease, owner generation and original native
request. Cleanup can reference an old deployment but must operate only on
the matching recorded old attempt. The server arms cleanup before sending;
the engine must support idempotent attempt-only release that fences any
delayed reservation. Unknown or failed cleanup is not treated as a miss.

There is no stock engine runtime installed. The Worker operation returns
unsupported without an explicitly installed private provider; the server
optimization remains off by default. The CPU fixture uses actual loopback
HTTP, the normal server Worker client and the real Worker authenticator
around a controlled engine fixture. It does not perform real model/runtime
reservation or GPU KV retrieval. The remaining step is to install an
engine-side lifecycle implementation that binds the original vLLM request
and emits the existing actual per-rank result, then run the normal product
2P1D acceptance.

The preceding server integration's exact 66 tests passed under
`--runtime=runc --network none` with no GPU/RDMA device nodes
(log SHA-256 `0f8382793ca3b8617b5c4ccc070b7dcb34379a3602f3d3dd58e42f2c611a75c8`).

Managed Worker candidate validation: 72 total targeted tests passed under
the same explicit runc/no-device setup (log SHA-256
`45734290d94dede422bb58fd105c391b9f9e59a06182d68bf261fb4c1530d2dd`).
