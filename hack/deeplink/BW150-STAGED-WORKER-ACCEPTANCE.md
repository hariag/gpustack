# BW150 same-host staged Worker: isolated acceptance and release gates

This is the **DLRouter / DLSlime host-staged TCP compatibility profile**, not
native Hygon DLInfer, native LMCache, RDMA, GPU-direct or a publicly deployable
GPUStack model. Do not use it to enable production or general-purpose PD.

## Scope and prerequisites

- Standalone non-root GPUStack Server and Worker, fresh disposable database and
  private loopback-only network namespace; no public listeners or production
  database. Keep the normal cluster Docker daemon and workloads unchanged.
- Two distinct Hygon BW150 DTK devices, authenticated fresh inventory with
  worker ID/UUID, current server generation and sequence, physical UUID and PCI
  identity, and enough physical VRAM for the reviewed role minimums.
- GPUStack tracked checkout at an exact reviewed commit. A source checkout is
  not a built distribution: build the generated UI and obtain the exact
  prerequisite tool binaries required by that revision before going offline.
  Do not copy an old Python source overlay to make a checkout runnable.
- Separately reviewed local runtime image (non-root UID/GID are present in NSS,
  no extra capabilities), explicit CDI devices per role, read-only reviewed
  model and role/sidecar/plugin/material inputs. Local image config digest is
  NOT an OCI registry manifest, even if the image has a manifest label.

## Operator approval and staging

The profile is `deeplink-bw150-local-staged-lab`, transport
`dlslime-staged-host`. Both roles share the reviewed base image and identical
model/tokenizer/KV contract. Public create/update/draft admission remains
closed; do not bypass the regular API on a production database.

For a disposable test, use the isolated fixture to seed only desired-state
PENDING instances after the genuine Worker registers and installs the reviewed
runtime owner. Do not seed placement, sealed reservation, ports, active proof
or RUNNING states. Let the normal scheduler and Worker perform those steps.

The Server operator sets:
- `GPUSTACK_DEEPLINK_BW150_STAGED_ISOLATED_ENABLE=1`
- `GPUSTACK_DEEPLINK_BW150_STAGED_REVIEW_POLICY_FILE` to a reviewed private
  JSON policy file (array of `BW150ReviewedStagedPolicy` entries).

Each policy has the exact current worker ID, UUID and server generation,
physical minimum VRAM for both roles, and a `BW150StagedRuntimeArtifact`
containing transport, profile digest, reviewed upstream base manifest,
actual image config digest, role program digest, staged plugin manifest
digest, sidecar program digest, input tree digest, and model-tree-v1 digest.
The digest must match the real bytes; registry manifest provenance is an
independent gate.

The Worker operator sets the same isolated enable flag, plus:
- `GPUSTACK_DEEPLINK_BW150_STAGED_ADAPTER_ROOT` to the canonical absolute
  directory of the separately reviewed adapter.
- `GPUSTACK_DEEPLINK_BW150_STAGED_ADAPTER_MANIFEST_SHA256` to the independently
  reviewed SHA256 of its existing manifest bytes (including `sha256:`).

The package contract is `adapter-manifest.json`, exact JSON object with
`version: 1` and an `entries` mapping from relative POSIX names to SHA256
digests. Include `gpustack_deeplink_staged_adapter.py` exporting
`async install(worker)`. Pin every package file, including transitive
local adapter sources and licenses, with no extra files or symlinks. The
reviewing operator should hold the package immutable throughout the Worker
lifetime; hashes alone are not code provenance or OS-level immutability.
The source here provides the contract and authoritative Worker bootstrap,
not distribution rights for a vendor-specific adapter or runtime image.

Before starting the Worker, run the offline integrity checker against the independently
reviewed pin from the GPUStack source environment:

    PYTHONPATH="$PWD" python hack/deeplink/verify_bw150_staged_adapter.py \
      --root "$REVIEWED_ADAPTER_ROOT" \
      --manifest-sha256 "$APPROVED_MANIFEST_SHA256"

The checker invokes the same package reader as the Worker, but never imports or
executes the adapter itself. It reports integrity only, not admission or
provenance approval, and exits nonzero for a rejected package.

The loader verifies file set, ownership, modes, canonical path, bounded
sizes and the independently pinned hashes before executing the adapter entry.
The Worker refuses embedded, root, non-loopback or non-isolated activation.
The staged policy and native review are independent; do not use native
LMCache artifact labels as staged approval.

## Acceptance checklist

1. Confirm true Server and Worker READY, authenticated device inventory and
   installed isolated runtime owner, then enable only the exact reviewed policy.
2. Wait normal scheduler placement (do not force instance state). Verify the
   selected physical Prefill and Decode devices differ, both published ports
   belong to the current attempt, and worker-assignment/proof reads use the
   three specifically allowed authenticated GET endpoints.
3. Observe actual private Docker workloads, not mocked launch plans. Confirm
   both non-root preflights, role startup and both actual instances RUNNING.
4. Require private Router model listing HTTP 200 and deterministic inference
   through that Router. Compare output and token usage with standalone Decode;
   collect before/after Decode source counters demonstrating transferred
   external prompt KV, the minimal expected local compute and no local cache
   hit. HTTP 200 alone is not PD evidence.
5. Submit an intentionally out-of-profile request; require rejection
   (no fallback/recompute), no Decode source-counter movement. Verify later
   positive traffic if qualifying a repeated-request/recovery scenario.
6. Delete the model using the authenticated API, verify matching workloads
   and sidecars drain; terminate only disposable owned processes; verify
   both physical cards idle and the normal Docker daemon unchanged.

Archive exact Git revision and dependency versions, private manifest hashes,
observed placement and state timeline, preflight and real inference receipts,
negative counters, API deletion receipt and cleanup status. Keep credentials,
private paths, host identifiers and raw secrets out of public commits.

## Release gates not closed by this profile

- Official Hygon BW150/gfx936 DLInfer package/recipe, compatible DTK/HIP/Python
  ABI, documented native transport and supported role matrix, vendor-signed
  or independently verified platform manifest/provenance and licensing.
- Reproducible reviewed adapter/runtime distribution with immutable package
  and OCI digest, full dependency/SBOM and security review.
- Normal public model admission and lifecycle authorization under explicit
  product review, restart/crash and stale-generation tests, concurrency,
  multiple P/D pairs and multi-host transport evidence.
- Cross-vendor and RDMA/GPU-direct results require separate hardware tests.
  Never infer support from same-host CPU-staged TCP.

Unit tests are useful but do not substitute for the above real-device receipt.

## Isolated hardware receipt, 2026-12-24

Exact tracked source commit `43dca656d6c7bc17a69ed7752508f64b51813f6d`,
with generated ignored UI and exact offline tools (gguf-parser 0.32.0,
fastfetch 2.25.0.1); operator-pinned private adapter manifest, not an
upstream source overlay. The 1203 selected regression tests passed.

On two BW150 devices, actual normal Scheduler placed Prefill and Decode on
different physical devices; both true private Docker roles reached RUNNING
with non-root CDI preflight. The Qwen3-0.6B check observed:

| Check | Observed |
| --- | --- |
| Router model list | HTTP 200 |
| Positive routed completion | HTTP 200; identical text to standalone Decode; 49 prompt / 2 completion tokens |
| Decode source deltas | external KV +48, local compute +1, local cache hit +0 |
| Out-of-profile request (50 prompt tokens) | HTTP 502; Decode counters unchanged |
| Authenticated model deletion | HTTP 200 |
| Scoped role cleanup | PASS; final exit 0; both cards idle |

This receipt is limited to one same-host staged pair in an isolated
experimental configuration. It neither qualifies native DLInfer nor
authorizes public admission or a registry release. Full run evidence stays
with the operator, rather than committing private logs or test credentials.

## Repeated requests and bounded client admission

A subsequent isolated hardware receipt observed three valid sequential
requests of 49, 65 and 49 prompt tokens with HTTP 200, matching independent
Decode text and usage. External KV source deltas were 48, 64 and 48; each
used one local prompt token and zero local cache hits. Three interspersed
50-token requests were rejected with HTTP 502 and unchanged Decode counters.
Model API deletion, scoped cleanup and final exit 0 were observed.

A simultaneous two-client run then returned HTTP 200 and 502, with Decode
counters reflecting only the first 49-token request. The reviewed private
role supervisor has capacity one, not true multi-transaction capacity.
Do not increase this capacity solely to make a concurrency test pass.

The generic `IsolatedStagedSingleFlight` helper provides bounded client
admission (one execution slot, at most three waiting clients, a bounded
wait and authoritative readiness predicate). Hold its slot across the
complete staged P/D executor, not only Prefill. A cancelled transport
does not establish drain. The operator's private adapter supplied a
readiness predicate requiring an open coordinator with no live
attempts and no jobs in either role supervisor. The helper does not
authenticate or compute that readiness itself, and does not enable
public admission. Queue overflow or slot timeout is 429; unproven drain
timeout is 503. These are unit-tested states, not hardware capacity
benchmarks.

The exact tracked hosted tree of commit 328f77b was independently rebuilt
from the preceding clean checkout and blob-matched changes after a fresh
remote clone encountered TLS failure; the local commit ID differed,
but the tracked tree matched exactly. The private reviewed adapter
integrated the queue with the same role capacity of one. In this isolated
hardware check:

| Simultaneous clients | HTTP results | External KV | Local compute | Cache hit |
| --- | --- | --- | --- | --- |
| 2 (49, 65 prompt tokens) | 200, 200 | 112 | 2 | 0 |
| 4 (49, 65, 49, 65 prompt tokens) | 200 x 4 | 224 | 4 | 0 |
| Subsequent single-request recovery | 200 | 48 | 1 | 0 |

Every result matched an independent Decode baseline. Three negative
50-token requests returned 502 with no counter change; subsequent
valid traffic succeeded. Authenticated API deletion and scoped cleanup
passed (exit 0, both devices idle). This qualifies simultaneous
**client admission with serialized backend execution**, not parallel
compute across multiple staged transactions.

The latest selected GPUStack/management-route regression in the exact
tracked tree was 1252 passed, 1 skipped, 30 subtests. Separately, 41
previously dependency-blocked Router/KV lab tests passed in the pinned
Python 3.12 Router environment specified by the lab Dockerfile; Router
test/source files were unchanged by the queue helper. These are two
appropriate test environments, not a single combined test invocation.

## Real role fault and exact ownership cleanup

A separate isolated hardware fault exercise first verified positive staged
P/D and negative request evidence. The test stopped only the uniquely
identified disposable Prefill run container in the verified private engine,
not a global daemon or production workload. The next valid request returned
HTTP 502; the still reachable Decode metrics remained exactly unchanged.
Prefill transitioned from RUNNING/attempt 0 to ERROR/attempt 1 while Decode
remained RUNNING/attempt 0. Model API deletion returned 200. The initial
fault exercise ultimately cleaned both workloads, but generic age-based
orphan cleanup reaped the older Prefill workload, bypassing the staged
owner's explicit drain boundary.

Commit e114bfd repairs that boundary: only a permanent deletion can ask
the existing staged runtime owner to stop its exact known older attempts.
A newer owned attempt makes a stale deletion fail closed, mismatched
workload identity is not deleted, and pending sidecar drain stays pending.
Ordinary (nonpermanent) stop still targets only the exact attempt.
The generic workload cleaner skips staged-owner workloads; an unknown
owner after a Worker process restart requires explicit reconciliation,
not deletion inferred from name or age.

The exact tracked hosted tree of e114bfd was independently rebuilt and
verified from the preceding exact tree and seven matching Git blobs;
the local commit ID differed but the tracked tree matched. A fresh,
separate fault test repeated the actual scenario. Positive PD and
negative profile checks passed first, the owned Prefill was stopped, the
subsequent valid request returned 502, and the surviving Decode counters
remained unchanged. Prefill ERROR/attempt 1 and Decode RUNNING/attempt 0
were observed. Authenticated model DELETE returned 200; the Worker owner
stopped both roles, no generic orphan sweep was recorded for this model,
the explicit owner-only cleanup assertion passed, final exit was 0 and
both physical devices were idle.

The latest core GPUStack regression on the exact tracked tree (including
the generic orphan cleaner regression) was 1277 passed, 1 skipped,
30 subtests; the separate pinned Router lab's 41 passing tests cover
unchanged Router/KV lab files. Neither this fault receipt nor the
single-flight queue qualifies persistent Worker process-crash recovery,
multi-host transport, native DLInfer, or production admission.
