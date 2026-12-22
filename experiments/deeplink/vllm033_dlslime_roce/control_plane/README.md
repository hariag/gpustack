# Reference: GPUStack-owned transport session for staged DeepLink model KV

This is an independent, in-process contract and CPU test module. It opens
no ports, starts no Worker or device, and is not wired into GPUStack or
DLRouter. It does not replace the GPUStack Server's authenticated data model
or the DLSlime native completion implementation. The preceding real model/RoCE
reproducer uses a lab coordinator; **SSH is not a production transport/control
dependency**.

## Integrate with the existing native role lifecycle

The reviewed native BW150 role contract in GPUStack PR #19 uses authenticated
assigned-Worker `GET /v2/model-instances/{id}/native-bw150/v1/prepare?restart_count=…`
while SCHEDULED, the existing Worker instance update/INITIALIZING transition,
and `GET /v2/model-instances/{id}/native-bw150/v1/start?restart_count=…` while
STARTING. These are placement/container lifecycle operations, not ongoing
request-level transport rendezvous. The generic p/d execution configuration
must continue to reject staged profiles by default. This branch changes none of
those endpoints or files.

1. **Enrollment and startup.** After native role launch, a Worker reports
   assigned role/runtime readiness through the authenticated Worker control
   channel. The Server binds worker identity, deployment ID, model file
   fingerprint, runtime artifact, and current assigned instance/generation.
   A deployment authorizes the transport, role and matching layout explicitly.
   Do not infer device or expose a new unauthenticated listener. The Worker
   supervisor owns the matched engine and sidecar together and treats restart,
   reassignment and cancellation as lifecycle events.
2. **Admit and prepare.** Router receives the P model offer for this admitted
   request. An internal Server-owned staging adapter uses the verified assigned
   workers, never caller-supplied hostnames/IPs/NICs. Check immutable artifact
   pins on **both** roles before allocating or launching any transfer sidecar,
   and check layout/model compatibility and per-request capacity. Bind one
   attempt to tenant, request, deployment and two exact Worker assignments.
   Use the existing authenticated Worker client/service pattern for the
   request-level events once it supports them. Do not turn the reviewed
   PREPARE/START model-instance state into an arbitrary sender socket.
3. **Native handshake.** Each role submits a fresh vetted descriptor via the
   trusted control path. The Server relays a descriptor only to its authorized
   peer and records a pair hash tied to the current attempt, identities and
   descriptors. This reference ledger only stores descriptor digests, not
   descriptors or RDMA registration keys. Both assigned Workers must report
   endpoint connected for that exact pair. After that, only the authenticated
   sink can report that it submitted a receive. Source starts sending only
   after receiving this matching arm (not a sleep or a stale READY). Actual
   data goes on the isolated/approved native RoCE host-staged link. If TCP is
   an approved profile, report it explicitly; no substitution at runtime.
4. **Receipts and use.** Actual native QP completion and payload digest/length
   validation are Worker responsibilities; two separate authenticated current
   receipts with the same bound offer permit the Router/Server to expose the
   data once to the assigned D worker. In the vLLM 0.33 adapter, a load failure
   must use `KVConnectorTransferResults.failed_recving` and a corresponding
   finished receive, with `kv_load_failure_policy=fail`. Destination completion
   must report the actual external tokens consumed for this request; offered or
   candidate prefix counters are not proof. The ledger cannot prove that a
   Worker actually performed this work, only enforce the event contract.
5. **Fail closed and reclaim.** No valid bound pair/arm/receipts means
   no Decode request and no recompute fallback. Use a Server-authoritative
   monotonic deadline and process-scoped Worker leases. Deadline, cancellation,
   health failure and generation changes mark stopping; do not free active
   memory or unregister MR based on a timeout alone. Each Worker reports
   actual native quiescence, an isolated child process reaped, or an explicitly
   confirmed never-started phase. Retain terminal replay prevention and refuse
   capacity rather than evict a live lease. When both reaped, remove payload
   and sensitive descriptors; retain only redacted authorized audit data.
   Real recovery requires durable state and a Worker generation fence outside
   this deliberately in-process example. The caller must check current Worker
   authorization for every callback; it cannot delegate authentication to the
   dataclass equality checks.

The first permitted real integration test is a single explicitly supported
deployment pair. It must measure normal GPUStack Worker startup/authentication,
same-attempt real P and D receipts with genuine accelerator KV consumption,
and failure without fallback (no D traffic if no valid receipt, sidecars not
started when either pin fails, source/sink payload and ownership reclaimed).
GPU direct, cross-layout operation, LMCache affinity, C500 model and
broad matrix acceptance are independent gates, not implied by this module.

Run from this directory:

```bash
python -m unittest -v
```
