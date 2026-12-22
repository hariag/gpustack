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

## Worker-owned native lifecycle

The opt-in runtime owns leases by (instance, server attempt) and binds
model/group/spec, Worker placement, launch PID/restart and a distinct owner
epoch. A Worker extension may install a per-worker runtime on the ServeManager
and register its local engine only after validating that exact managed launch.
Registration starts local expiry/reaping; unregister before changing owner
generation, and close at extension shutdown. The default Worker does not
install or register it; a registered runtime with no engine on its selected
Prefill returns explicit unsupported and permits the original route.

`EngineOwner.hold` must obtain a real dormant native request from the managed
engine and pause at the existing native lookup boundary; `resume` adopts that
same ID, never sends another OpenAI request; `abort` fences the attempt before
cleaning partial or admitted work. The runtime fences early release and
rejects duplicate resume, expired state, and different claims. Cleanup
failure does not report success or permit fallback. Run over the existing
bounded trusted management channel; the default 12-second tombstone must
outlive the wait/transport and cancellation uncertainty. This is a bounded
single-worker lease, not a process-durable distributed ledger.

`observe_device_future` mirrors the exact real
[`f104320` observer](https://github.com/hariag/gpustack/commit/f1043205993c7c8d22faf3eeae67c151c10da26e):
record only after the original device future's synchronous result is exactly
True and contains its actual completion event. The runtime accepts one
successful shard per configured rank, with consistent native ID, attempt,
owner generation and token count. Do not pass raw messaging futures or infer
success from completion lists. The provider must bind shard reporting to the
registered engine through its trusted local executor; the observed TP=1
real result does not establish production multi-rank correctness. Output
still requires the independent P/D transport and existing Decode path.

Stock vLLM 0.33 and LMCache 0.5.8 do not provide an externally safe published
dormant/adopt/abort API. The isolated previous proof used fixed lab holds
and files; neither is used by this runtime. A production engine hook must
expose scheduler-owned lifecycle commands and actual rank results through
private authenticated local IPC or the managed engine process boundary.
Only then repeat normal GPUStack API 2P1D, actual external Decode counters,
fault controls and graceful teardown; no current production enablement.

Under explicit runc, no GPU or RDMA devices and only loopback networking,
89 targeted tests passed. The HTTP fixture exercised real Worker auth,
client and runtime, with synthetic engine futures (no real GPU/LMCache
read made in this run). Log SHA-256:
`d502581aae1bd33e3e99744dc6ed78aa2687ec8309e88dff95345a5da19e3350`.

## Locked vLLM / LMCache connector extension

The supported source set for this experiment is
[vLLM v0.33.0 commit 4ba787e](https://github.com/vllm-project/vllm/tree/4ba787ec9959e566d3b587a796dff07673324da5)
(the tag object SHA is `3a4d82f5...`) and
[LMCache v0.5.8 commit 651617e](https://github.com/LMCache/LMCache/tree/651617efcd556edf27387b646997869a2805fad2).
The extension uses vLLM's ordinary `AsyncLLM.add_request` and reads the
native `RequestOutputCollector.request_id` assigned by vLLM; it does not
equate an OpenAI request ID, alias, or header with native ownership. The
private generated alias is only an abort handle during partial submission.
Stock `pause_generation` is engine-wide, not per-request admission.

The trusted Worker-managed extension must install the same bound control
in the appropriate participating processes before loading the connector.
`register_local_connector(control, binding)` registers `GPUStackNativeOwnerV1`
via the standard vLLM connector factory; an explicit private managed
profile may select it as the LMCache component next to NIXL and create
`VLLM033Owner` with the real local `AsyncLLM`. Use the same versioned
daemon owner fence from the earlier real-device experiment. This file is
not a stock deployment recipe.

- Reserve uses private admission capability and exact token IDs. Lookup
  and locks use the actual scheduler-assigned ID. The connector holds
  that lookup until private claim, never substitutes a second lookup,
  and does not schedule a fenced late submission.
- The Worker reads the actual successful original device future and
  fences/stitches every exact rank to the same request. Unclaimed native
  pin locks are explicitly released on cancellation using the captured
  native lookup kwargs. Engine abort alone is not cleanup proof.
- The retained collector's transfer metadata must name the same native
  Prefill ID; the independent existing P/D transport still validates
  the opaque handle and completes before real Decode.

The supplied `LocalEngineControl` is a trusted in-process contract
implementation. Stock AsyncLLM launches the engine core in a different
process, and rank executors do not share Python state. Before a real
managed experiment, a deployment-owned authenticated **private local
IPC** must implement this control for those processes, including positive
scheduler cancellation and per-rank device results. Merely setting an
environment variable, exposing a writable file, reusing the old static lab
gate, or registering the module in an API launcher process will not make
it safe or functional. Do not enable it on a public Worker, infer success
from normal output, or claim standard API 2P1D until that IPC is done and
hardware tested. Unknown or missing installed lease capability stays off.

To verify installation without launching an engine, place the checkout on
PYTHONPATH together with the pinned vLLM/LMCache installation and run
`python -m gpustack.native_prefill.probe_installed`. Actual image packages
imported and registered the connector using runc, with no GPU/RDMA nodes:
log SHA-256 `09a4e8cfd09e013ada8fdfb2372ecc1ed58936d27b79048220f5bd387c1a59d3`.
The wider strict CPU suite passed 94 tests (log SHA-256
`53dc9e44d4217da7dd461833e437a0a234700cf01a4ceae065ebd0163a1673fd`),
including fixture implementations of the exact native API and bridge.
Neither check performs inference or actual cache transfer.

## Private same-deployment process transport prototype

The vLLM v0.33 connector metadata hooks carry executor/scheduler step
metadata and completion information. They do not implement a frontend
dormant-admission, claim/cancel or Worker lifecycle RPC. The prototype
therefore uses anonymous inherited Unix socketpairs and the existing
connector hook, not a TCP listener, on-disk socket path, file flag,
distributed cache catalog or an externally supplied request ID.

One broker belongs to a single trusted Worker deployment binding/owner
epoch. A trusted launcher allocates all private endpoints before process
startup: one managed engine frontend, one native scheduler and one for
each expected executor rank. A connected endpoint is a capability bound
to its unique role; move only that child socket to its process by
explicit spawn descriptor transfer and close the sender's extra copy
immediately. Never fork with every open endpoint or pass these sockets
outside that deployment. A rank cannot claim, claim reports cannot
fabricate a device receipt and rank A cannot report as rank B. A launch
asserts role/epoch before running; there is no network registration or
protocol operation that changes role. The wire is bounded JSON with
explicit bytes encoding, not pickle. The native scheduler alone reports
the ID produced by the engine. Ordinary client/Worker HTTP headers do
not participate in this authorization.

The scheduler must actually call native lock release before acknowledging
an unclaimed release; a terminal callback cannot advance that state
before release confirmation. Missing rank, unsuccessful/no-device-event
completion, or actor disappearance yields no successful aggregate. Any
unexpected required-peer departure invalidates the broker cohort and
fences outstanding attempts; the Worker must treat cleanup as unconfirmed
until normal engine teardown/reaping verifies it. Normal shutdown orders
native Worker-owned abort/release before closing descriptors. A new engine
generation gets a fresh cohort, never another rank joining an old one.

The CPU test launches four independent spawned processes (frontend,
scheduler, two rank actors) and verifies real IPC, normal typed frontend
round-trip, late/invalid or unauthorized actions, release handshake and
abrupt rank exit. The exact suite passed 98 tests under explicit runc,
no network interface except loopback, and no GPU/RDMA devices (SHA-256
`208341d37a5b8f77ea7a8db80013b8868a5fa202d4b42a9b8b4e42990d7cf68d`).
Actual vLLM processes did not launch in this run. A managed vLLM bootstrap
still needs to pass the exact per-role descriptor into each engine/rank
process and register the connector there before attaching the real
engine lifecycle; do not enable this in stock launches. Only after
that work can the product acceptance exercise perform real 2P1D.

## Managed vLLM 0.33 spawn bootstrap

`ManagedEngineBootstrap.build` is an explicitly invoked, version-specific
local launcher adapter. It uses the actual pinned CoreEngineProcManager
and WorkerProc spawn path, because stock `worker_cls` and
`worker_extension_cls` do not pass a private scheduler/frontend descriptor.
It scopes the exact upstream context adapters around the dedicated managed
construction; unknown targets and other configuration objects receive
ordinary upstream processes and no descriptors. It restores original
factory functions when leaving the scope. No upstream source or image was
patched. This experimental compatibility hook must be re-audited before
a version change. Stock startup is unchanged.

The profile requires Linux, normal vLLM spawn, one local EngineCore,
DP=1, one node, the stock `MultiprocExecutor`, exact TP x PP rank count,
and an exclusive managed frontend per process. The worker-owned launcher
constructs the authenticated binding internally, assigns private
descriptors and registers the connector per role. Neither a request nor
an environment variable can assign an owner or rank credential. The probe
uses the ordinary vLLM spawn-method configuration solely to make the
upstream process start method explicit; this grants no access or role.

Under runc with no GPU/RDMA nodes, the installed vLLM 0.33 / LMCache 0.5.8
actually spawned EngineCore plus WorkerProc rank 0 and rank 1, registered
role-specific connector/channel in those real entry points, completed
all-role attach, and allowed a private frontend operation while the
children remained alive. All three had independent PIDs. A test-only
configuration sentinel deliberately stops each stock entry **before model
or device initialization**. Expected-stop tracebacks are part of this
smoke, not proof that models ran. Separate strict 98-case CPU regression
passed. Logs:
- Real upstream spawn/handoff SHA-256:
  `0776db39c5d4ce5a109a292ff1410dc74021639fb7de0bb0258c887047c28d13`.
- CPU regression SHA-256:
  `c20c2f682b270a45c5d89b54805b98fa162635e1ef7e020a52f03d089947c6cc`.

### Product acceptance still needed

A managed GPUStack launch must explicitly install this bootstrap inside
the actual vLLM frontend process, configure the pinned MultiConnector
owner + NIXL transport and epoch fencing, propagate true process/rank
readiness through the authenticated Worker lifecycle, and attach the
existing private Worker-owned runtime. Do not try to share a Python
object or PID namespace between a controller and a Docker model service.
An external Worker supervisor needs an explicit managed engine adapter
bridge; anonymous engine cohort IPC is not the Worker HTTP transport.
There is no automatic installation in stock GPUStack worker launches.

For a new authorized 227 window, reserve three verified idle GPU slots
(two Prefill, one Decode) and reuse the pinned local image/model. Stage
as a separate test organization/deployment. Enroll only the trusted
native endpoint and route; use the native GPUStack OpenAI handler with
an ordinary authorized org API key. Compare two hot prefixes (opposite
Prefill selection), one cold, wrong receipt, cancel/restart and an
unauthorized org. Capture same scheduler-native ID pin/claim and actual
device-event rank completion, Decode's true external token/byte deltas
and unchanged output vs the control. No unauthorized or failed request
may enter Decode; do not silently replay a guarded attempt. Confirm
no double metering and clean release before stopping the model, broker
and isolated resources. This candidate neither runs those model tests
nor claims production-ready KV-aware routing.

## Explicit Worker-to-engine management bridge

The Worker may call `register_worker_engine` as part of its trusted
deployment lifecycle, only if the private owner runtime was previously
installed. This refreshes assigned Prefill model instance with
`use_cache=False` and matches the exact owner/Worker/model/group/spec,
PID and restart before probing the settled frontend binding (including
the owner generation and rank count). The explicit vLLM frontend hook
`install_managed_frontend` builds the managed engine using the pinned
bootstrap, then exposes the bound engine through the deployment-private
Unix socket. No default Worker/engine starts or request authorization
rules change.

Run both services as the same dedicated non-root deployment UID, with
only those managed containers mounting a fresh, mode-0700 local directory.
The Unix path is only an address: both ends check kernel `SO_PEERCRED`
and the exact structured deployment binding; mount and UID isolation are
part of the trust boundary. Caller IDs, environment values, shared files,
localhost TCP ports and request-body claims are not authorities. The
directory must not be exposed to another workload sharing that UID.
Cross-node placement and user-namespace UID mismatch are unsupported in
this control bridge; the existing authorized Worker transport routes
cross-host requests to each owning Worker, not to a remote Unix socket.

The engine bridge keeps its own bounded lifecycle and forwards the
original all-rank device results only after local native validation.
The Worker validates them again. A socket timeout or EOF is not a miss
or positive release. Normal shutdown unregisters the launch and drains
native cleanup before closing the contained engine and removes only the
socket inode originally created by that launch. An abrupt engine failure
leaves cleanup unconfirmed; existing workload supervisor must retire the
failed deployment, not reuse the old mount/epoch. No uncertain request
may take a hidden default retry. Restart creates a new private directory
and owner epoch, not a reused endpoint.

Two **separate runc containers with distinct isolated network namespaces**
used the actual existing Worker HTTP management authentication, fresh
registration/engine probe, real Unix stream, both runtime state machines,
valid same native receipt, stale launch rejection, and true cross-container
cancel plus explicit acknowledgement. Both containers and only their
designated socket were gone after shutdown. Log SHA-256
`47d8e7e87f1836617bc2b057d1035d9c0d55351bb625efacd637c354d302127c`.
This used the installed CPU management image and a controlled engine
fixture; no real model or GPU cache was used. The earlier official vLLM
pre-device spawn proof is distinct. Reproduce with
`bash hack/deeplink/reproduce-managed-engine-bridge.sh sha256:<cached-CPU-management-image>`.

A live standard-API trial still requires the opted-in Worker deployment
to call both hooks for the real pinned engine frontend and register the
actual P/D transport transaction. Use three separately authorized idle
cards and the already installed vLLM/model snapshot; do not pull or
duplicate model/image files. Only then exercise the normal signed org
API, real two-hot/one-cold/cancel/restart scenarios and downstream KV
metrics. This candidate is disabled unless explicitly installed and has
not run the live model through the product ingress.

## Explicit real model profile and normal API plan

The trusted launcher may use `managed_vllm033_prefill` to construct the
actual vLLM AsyncLLM frontend with the approved local model, NIXL CPU
buffers and the pinned LMCache owner connector. It has no inference
listener. Only the private bridge receives Worker-managed attempts.
A separately configured isolated native API can use
`install_native_owner_admission` after its normal HTTP clients exist.
This is intentionally not a default server or Worker startup step and
does not enable the external gateway path.

The Decode adapter sends the trusted native NIXL handle over the normal
Worker inference proxy using a **fresh DB-backed** Decode instance and
Worker registration, matching tenant, model, group, spec, launch identity,
role and the exact retained native Prefill ID. It does not accept
inference client transport metadata or queue a replacement after a
failed guarded request. The production API preserves its normal
authorization, access control, cancellation and response paths.

Strict-runc CPU evidence:
- Real pinned vLLM 0.33/LMCache 0.5.8 image constructed official
  `AsyncEngineArgs` and typed MultiConnector profile against the cached
  model mounted read-only; no model initialized. Log SHA-256
  `57472250c4ddd6a9fd660f4b6556045f60716677256c8c5246507a79566c49bd`.
- The actual mainline Worker module imported with the previously cached
  small runtime 0.2.13.post2 wheel extracted to a disposable directory.
- 102 CPU regression tests passed, including standard Decode Worker
  proxy, scoped placement rejection, native API guards, managed HTTP
  and IPC. Log SHA-256
  `20d01104a637ff3c5f893a8c323ed6e69af6108dff1c277e1f9625ca8b3e4138`.

### One bounded three-GPU run, after preconditions

1. Before any GPU reservation, start a disposable full native GPUStack
   Server/Worker and DB with pinned complete dependencies. Create a true
   isolated organization, its authorized credential and a distinct
   denied principal through the regular management flow. Confirm real
   model/role assignments resolve to those authorization and placement
   rows. Do not synthesize Worker assignments or reuse production DB
   credentials. Check that the worker profile explicitly attaches the
   actual frontend/Worker hooks and the chosen Actor's launch generation.
2. Reserve three confirmed idle GPUs only after coordination. Reuse the
   locally installed `26a0b9ee...` image, pinned wheel and model via
   read-only mounts. No pulls, image exports or model copies. Give one
   GPU to each of P0, P1 and D; run two separate epoch-fenced owner
   daemons + connectors. Existing idle test Worker may only be temporarily
   paused if its all-GPU access creates a race and if normal DB confirms
   there are no requested/ready instances or active tasks. Capture its
   exact ID and preflight health; set a bounded cleanup trap that restores
   the same ID, verifies both health endpoints, and checks 8-card idle after.
   Leave any original Server/PG untouched.
3. Set an outer 5-minute GPU test deadline only after service readiness
   prerequisites. Warm disjoint prefixes in the controlled private
   Prefill endpoints, then submit hot A, hot B, cold, bad receipt,
   canceled request and denied org cases through the normal native API
   using ordinary scoped auth. Capture same native IDs, matching rank
   device receipts, actual Decode external-token/byte/failed counters,
   independent reference tokens and no repeated ingress usage. Compare
   actual stage transport and distinguish host-staged NIXL from DLSlime.
4. Failure to prove launch/tenant/receipt denies the success claim.
   Release controlled leases, terminate only test engine/worker instances,
   verify health/metrics and remove disposable resources. Keep bounded
   audit extracts, not private keys or full request logs.

This branch has not started a real model through those product APIs.
At preflight the older installed CPU management image was missing a newer
mainline optional Assistant SDK (`anthropic`) for the full Server import.
The native route and standard Worker CPU checks above do not replace
that service boundary. Resolve the normal isolated full service and
all placement verification first; do not use a stub Server on live GPUs.

## Full native CPU topology preflight

With the independently frozen dependencies, fresh PostgreSQL and official
GPUStack Server wheel (1763f990 tree; SHA-256
`2b90f26b7b779817a6e5de894dc4cfbf748be3051af251bac06c13a79425b252`),
the official API created two real test Organizations and an ordinary
non-admin member. The authorized Org's Docker cluster and Worker
registration credential were obtained through the normal HTTP API. The
foreign organization returned HTTP 403. The ordinary Worker reported
READY with zero GPU devices and zero scheduled model instances.
The independent Worker was reclaimed, Server process exited, and
PostgreSQL stopped cleanly. This test used Docker runc with no network
other than loopback, no GPU/RDMA nodes, no Docker socket and no model
launch. Result SHA-256:
`9a168794505355f8195147bcb55373c0f37fd1aae866de9e3f07c8440bdc2588`.
No permanent credentials or database are reused. The dependency gap
noted above is resolved by the approved frozen environment in this test.
The normal worker startup uses a cached exact gguf-parser v0.31.1
verified with official release digest, not a patched version check.

Use `bash hack/deeplink/reproduce-native-owner-organizations.sh <existing-management-image> <frozen-venv-root> <exact-wheel-dir> <official-offline-tool-dir>`.
The remaining GPU gate is security, not this organizational preflight:
the stock accelerator-bearing Custom ContainerExecution uses privileged
mode and the normal WorkloadPlan host network. Do not deploy a GPU role
under this default. A separate trusted protected profile must bind the
actual approved GPU identity/assignment and prove exact one-device
non-privileged Docker settings before normal start. No accelerator was
reserved or run during preflight.
