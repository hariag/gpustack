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
