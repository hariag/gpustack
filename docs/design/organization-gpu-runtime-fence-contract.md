# Protected GPU runtime: trustworthy local stop observation

The current Stock Worker legacy stop confirms assignment-level teardown.
`_legacy_stop_runtime_absent()` relies on workload names, model-instance
labels, a workload listing, and joining the provisioning process.
`_confirm_legacy_stop()` sends a token and restart count; the managed
stop reports current assigned entries. Neither can authenticate the
complete physical object set for an allocation, or prove a late create
cannot still materialize. Do not reuse those acknowledgments as quota
evidence. The stock restart path may delete before entering any new
launch guard, so a stock no-device Worker with no deployer cannot
validate the new runtime logic by receiving watch events alone.

## First runtime scope

Only one expressly enrolled managed Docker role, one known independent
runc runtime, with an authenticated endpoint and dedicated protected
local state. No legacy forked backend, shared daemon credentials,
unsupported deployers, subordinate runtime, cache helper, or SMG. Do not
turn on the scheduler or quotas for this contract. Ordinary Worker
runtime behavior is untouched. The local journal/adapter are proposed,
not deployed.

## Private adapter surface and authority

- `open_create(scope, permit)` takes a server-approved plan/fence
  identity, including organization, cluster, lease, model allocation and
  instance incarnation, Worker principal and confirmed epoch, stable
  daemon identity plus container-plan digest. The local durable
  transaction first checks that this exact generation's gate is open,
  then records a unique OPEN attempt. Its process-local lock is an
  optimization, not proof across processes/restarts.
- `record_created(attempt, inspected_object)` consumes the exact full
  immutable object ID returned by the authenticated daemon. Inspector
  reads that ID on the same daemon, matches immutable approved labels
  and actual placement only as corroboration, and records it durably
  before start. Do not use name resolution or a label match as object
  identity. Persist START intent before starting and serialize it with
  the local fence. A create/start request with unknown completion keeps
  its journal entry unresolved; rollback of a database write does not
  undo a runtime mutation.
- `close_gate(fence)` durably closes that generation before any
  deletion observations. It excludes new creates/starts, waits only
  within the finite observation budget for in-flight local attempts to
  reach known terminal state, and refuses proof while an attempt may
  still create/start. Kill, reboot, timeout, not receiving an object ID
  and daemon logout are not terminal no-object observations. For a
  crash between accepted create and recording the ID, the existing
  model does not provide a reliable exact recovery route: keep the
  affected lease charged instead of estimating from inventory.
- `observe_absence(fence)` reads the closed member journal at its
  durable sequence, bound to daemon instance and Worker epoch. Query
  every exact audited ID through the same authenticated daemon, require
  explicit authoritative NotFound for every required object, and
  confirm the journal boundary is unchanged before issuing a private
  authenticated observation. Any ID present (even exited), wrong daemon,
  generic error/None, unknown API response, or unreachable Worker is
  unknown. This first version leaves a member with no exact runtime
  object held unless a later reviewed never-started proof is defined.
- The Server release verifier accepts only opaque receipt records
  resolved against the registered Worker and true currently confirmed
  epoch, not a caller-supplied object list. Verify every lease member and
  all exact inspected objects and reject duplicate/conflicting receipts.
  Keep current complete frozen cohort, one allocation generation, and
  durable local close provenance. Perform verification under existing
  Worker → instance → policy → lease locks with the same-fence check.
  No release route exists in this candidate.

## Mandatory test boundaries

1. Ordinary flow does not open a protected local journal; protected
   unconfigured, incorrect plan, daemon swap, wrong real Worker, or
   superseded epoch cannot reach runtime create.
2. Freeze before create rejects; freeze while create is in flight waits;
   a successful delayed create must be discovered before absence proof.
   Inject the crash at runtime response arrival: replay cannot release.
3. Freeze after create but before start rejects the late start; successful
   stop requires runtime object removal and NotFound for the exact
   immutable ID. Changing a reused workload name should not permit an
   operation on another object.
4. Wrong ID/daemon/scope/epoch, runtime 403, malformed reply, disconnect,
   timed out retries, stale local claim, and empty/partial/duplicate
   cohorts cannot make a receipt. An exited but existing ID is still
   present, not absent. Unavailability does not change accounting.
5. With a real future admissible no-device daemon, confirm create→inspect
   →start→exact delete→NotFound for an ordinary legit CPU model, and a
   **distinct** governed review of protected deny boundaries. Do not
   represent an ordinary no-device proof as a physically deployed GPU
   role or apply it to previously launched real workloads.

The live runtime gate is not yet opened. On 227 the root volume has
only ~140 MiB over the lightweight fixture startup threshold, and the
data volume has ~300 MiB above its hard floor. The exact runtime and
safe isolation/commit contract need review before provision; no daemon
clone/layer download/socket mount was attempted in this stage.
