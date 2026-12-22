# Protected quota: official Runtime lifecycle extension review

Baseline: GPUStack cumulative review `0e3a22f9dd70cdc9f5c60796b6c429a8e80c34b2` pins
`gpustack-runtime==0.2.13.post2`. The [release on PyPI](https://pypi.org/project/gpustack-runtime/0.2.13.post2/)
points to the public [Apache-2.0 Runtime repository](https://github.com/gpustack/runtime).
[Exact tagged Docker source](https://github.com/gpustack/runtime/blob/v0.2.13.post2/gpustack_runtime/deployer/docker.py)
matches the official cached wheel's Docker source byte-for-byte (Git blob
`9dcdbeeecad8650cb181bcd8205d2ce8b25c83c9`, SHA-256
`7593853bc831c936842b1b90dd4ea7a3b7cf0116ede8ff92320a6e97e5161b08`;
wheel SHA-256 `b946abaff2f1d4abf6a21ed0c6cd7313cb659b4934d39e48130e39a71a9ee2cd`).
This diagnosis is based on that release, not the older Python runtime
installed in the previous generic QA image.

## Four missing supported capabilities

1. **Pinned transport.** The existing `DockerDeployer._get_client`
   uses the environment (may fall back to the stock host). A protected
   instance needs the operator-enrolled *private connector capability*,
   verified against stable daemon identity and the current Worker epoch
   before any per-object operation. No environment fallback or socket
   discovery. Server approval of an address alone is not authentication.
2. **Complete native create inventory.** The method `_create` groups
   pause, init, run and the optional unhealthy-restart helper, with
   Docker create sites in `_create_pause_container`,
   `_create_unhealthy_restart_container`, and `_create_containers`.
   Creation may reuse/delete objects by names and specification labels.
   A protected entry must enumerate every role as native planning
   produces it, commit an OPEN intent before each SDK create, never
   reuse/adopt/delete-by-name, persist the complete immutable ID and
   independently inspect canonical actual fields before proceeding.
3. **Ordered explicit start with a closed fence.** This release's
   bundled create path immediately starts the components. Generic
   `_start_containers` also restarts and unpauses existing objects.
   Protected creation must retain native component order without this
   implicit recovery or an unjournaled helper issuing independent
   operations. Close the local generation before teardown, reject later
   create/start, and do not issue proof if any operation remains OPEN.
4. **Exact, typed absence.** Existing `_get/_delete` are
   workload-name/label/list-oriented; a missing workload result is not
   exact object absence. The extension must inspect the full ID on the
   same enrolled authenticated daemon and distinguish real NotFound,
   present, unknown, wrong scope and errors. Collect complete frozen local
   inventory, then let the Server separately verify all Worker members
   and commit a single lease release. Do not mount an acceptance route
   until this authority exists.

## Minimal proposed Runtime patch surface (unapplied)

Add a versioned internal protected-Docker capability taking an already
bound private connector and an opaque policy/ledger callback. Default is
absent; **an enrolled protected invocation cannot call the default
deployer**. No general registration, env override, HTTP, or change to
the default worker. Retain `_start_containers` signature and ordinary
behavior for the existing CPU workload checks. Introduce one guarded
helper for each native transition, not a competing workload builder:

| Existing point | Opt-in protected behavior |
| --- | --- |
| Entry at `_create` | Require actual selected private connector; verify actor/daemon and capture capabilities before sending calls. Preserve native plan expansion. Reject unmanaged helper modes *before* any mutations. |
| Three native create call sites | Feed finalized effective immutable spec and role from native plan into one audited dispatcher; journal future operation, run existing SDK create; exact-inspect and journal returned full immutable ID with role/approved spec. Treat ambiguous outcomes as OPEN; no auto pull, runtime fallback, name reuse or quiet cleanup. |
| Four component start calls in `_create` | Preserve pause → init → run → helper order, but protected start may act only on audited full IDs through the journal gate. Keep legacy `_start_containers` unmodified for callers with no capability. Initially reject host namespaces, ephemeral auxiliaries not in the audited plan, autorestart policies, health teardown helpers that can independently create/restart, and indirect/reconciler restart. The helper create/start call sites must still be guarded defensively. |
| Protected explicit stop/inspect | Close same generation and wait for already-open attempts to converge. Act only on exact recorded IDs; classify explicit same-daemon exact 404 as absence, never a timeout, permission failure, empty list or a status string. Return a local observation, not a Server receipt. |

The generic Runtime owns native create/inspect/start ordering and topology;
GPUStack owns the SQLite journal, Worker identity, existing immutable
reservation, Server authorization and release. The policy callback may never
introduce arbitrary runtime targets or take a public Docker socket.
Runtime canonicalization must compare actual resulting HostConfig/config
fields and pinned image digest; model-managed labels are only corroboration.

## Validation and maintenance

Source-only inspection verified all three native SDK create sites and the
four component dispatch sites at the pinned tag. The candidate's earlier
adapter tests cover the persistence contract but do **not** prove any
SDK/native call-site changes. A runtime patch must add instrumented
native-deployer contract tests for every component and ordinary dispatch,
all failure paths after native mutation, no adoption/name cleanup for
protected scope, automatic helper exclusion, and exact NotFound
classification. Then, and only under available isolated scratch, test a
real private device-free daemon and exact IDs under real crash/timeout
and full cleanup before considering A10/GPU, subordinate workers, or
server release. Falling back to a fake daemon or opening the host socket
would not close this dependency.

Prefer an upstream Runtime change and official pinned release. A local
patch is useful for source review but does not authorize a new public
fork, replace the existing dependency, publish a wheel or change
production. A divergent maintained fork would require owner's
authorization, reproducible signed build, fixed upstream commit and
artifact digests, explicit opt-in package resolution, update ownership,
and ongoing upstream regression/security maintenance. No alternative
Runtime has been installed for this audit.

## Local review patch and reproducer

This branch adds only the two-file candidate patch and a synthetic SDK
probe under this review directory, not a third-party source tree. Apply
`patches/protected-docker-post2.patch` from the root of the **official exact
Runtime tag** (or extracted exact wheel), only in a new temporary checkout.
`git apply --check` and independent byte comparison against the validated
candidate passed. In the opt-in native patch the helper dispatch remains
centralized but autonomous health helper and restart policies are refused
before runtime mutations; they are not a positive protected supported
phase. Native pause/init/run use journal-backed explicit create/start;
unsupported managed modes still fail closed. The short-lived init case
that cannot provide a positively inspected running state keeps its
intent unresolved, rather than guessing it ran. A real reviewed callback
for the pinned private connector and immutable actual runtime config is
still required; the illustrative tests intentionally use a synthetic SDK.

Under the exact extracted wheel with Python 3.11, Docker SDK 7.1.0, no
device, no daemon/socket/network, these official exact-tag eight test
files ran: `test_container_mounts`, `test_container_spec_recreation`,
`test_docker_rdma`, `test_docker_status`, `test_host_pid`,
`test_privileged`, `test_termination_grace_period`, `test_workload_status`.
The baseline passed **192**. Applying the candidate, those same tests plus
`patches/protected_docker_post2_probe.py` passed **197**. Run the above files
and probe with `PYTHONPATH=<temporary exact Runtime tree> python -m pytest
-q` in the same no-device/no-socket tests scope. Logs SHA-256: baseline
`ba90496ffe27865cc562e1a6a5cbbfa88ce6b0121ca52936d74fded6e795793b`,
candidate `8176f05309c3c675db48ce7cbf6092a81ba4d4fa32b086bbd6872b89b7b2b490`.
The test containers were removed. No dependency or Worker change, official
repository write, fork, wheel publication or real Docker validation.
