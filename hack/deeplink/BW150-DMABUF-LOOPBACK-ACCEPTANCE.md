# BW150 hardware acceptance extension: DMA-BUF and local RDMA

2026-12-24. This is a narrowly scoped hardware experiment, not a supported
production profile, published runtime image, or implementation of official
DLInfer. Multi-Prefill work is deferred. The public staged profile remains
closed to normal deployment admission.

## Sustained isolated Worker test

The executable tracked tree matched hosted commit
`e114bfd8aec57a538393fb5d5d157003a2adfb68` (tree
`6b08c42137fe9eee39dd36725c0c9d3055b467e7`). Generated UI and pinned
offline tools were supplied separately; the independently verified private
adapter contained 92 manifest entries. A fresh actual GPUStack Server,
Scheduler, Worker, isolated Docker and PostgreSQL placed one Prefill and
one Decode on two distinct BW150 cards.

The Qwen3-0.6B FP16 staged TCP profile was exercised for ten waves alternating
two and four simultaneous client requests. The backend was deliberately
single-flight with bounded queue admission, not parallel backend compute.

| Observation | Actual result |
|---|---:|
| Valid wave requests | 30/30 HTTP 200 |
| External Decode prompt tokens in the 30 requests | 1,680 |
| Local compute tokens / local cache hits | 30 / 0 |
| Negative requests, including after recovery | 11/11 HTTP 502; Decode counters unchanged |
| Recovery request | HTTP 200, external 48/local 1/cache 0 |
| Actual standalone output and token usage parity | All positives |
| Model DELETE | HTTP 200 |
| Scoped process and model cleanup | Exit 0; both cards idle |

The 30 routed nonstreaming HTTP calls had E2E P50 1,099.086 ms and
nearest-rank P95 2,491.559 ms; sample sizes were 10 at concurrency 2 and 20
at concurrency 4. These are controlled short-request observations with
queue wait, not TTFT/TPOT, production load or scalability claims. Standalone
baseline P50 was 66.016 ms. At 114,688 bytes/token, 1,680 tokens correspond
to 192,675,840 bytes of model KV (calculated, not a wire byte counter).
The additional recovery request is excluded from the timing and 1,680-token
wave totals.

## Independent HBM memory registration

On the same two physical BW150 cards (DTK 26.10), as a nonroot user and
without host configuration changes:

1. The active local RDMA NIC registered a 64 KiB ordinary host allocation.
2. Each GPU allocated and verified 64 KiB of HIP device memory.
3. Ordinary `ibv_reg_mr` on each HIP device pointer failed with EFAULT.
4. On each card, actual `hipMemGetHandleForAddressRange` with the DTK
   header's DMA-BUF FD type returned success and a valid FD.
5. Each FD was registered using `ibv_reg_dmabuf_mr`, with explicit IOVA
   equal to the device pointer. Both registrations succeeded and were
   deregistered, FDs closed, and HBM freed.

This registration experiment initially created no QP or network traffic.
Registration alone is not evidence of actual DMA.

## Same-host NIC RC QP DMA-BUF write

A nonroot, separately compiled standalone verbs observer using the system
libibverbs 50.0-2build2 and matching extracted header package created a pair
of owned RC QPs on the same local NIC and same local RoCE v2 GID. No external
host was contacted, no connection was exposed, and no host settings changed.

* Host-to-host 1 MiB control: successful signaled write completion and exact
  data equality.
* Both 1 MiB HIP allocations registered via DMA-BUF.
* GPU 0 -> GPU 1 and GPU 1 -> GPU 0: 64 KiB and 1 MiB in each direction,
  four successful signaled write completions. All payload bytes matched
  independent source pattern and bytes outside the write range remained
  zero. The transfer used device-registered SGE and rkey/IOVA, with no
  application-managed host staging during the write.
* Exit 0 and both cards idle after cleanup.

This establishes an actual same-host hardware local RDMA DMA-BUF write,
not cross-host fabric throughput or a production KV connector. It is not a
claim about other NICs, drivers, topology or tensor layouts.

## Exact DLSlime 0.1.22 API-level experiment

The installed SDK wheel's original RDMA memory pool uses `ibv_reg_mr`
and the endpoint uses `ibv_mr.addr` for the transfer address.
An explicit process-only experimental bridge declared only two reviewed
HIP allocation ranges and their exported DMA-BUF FDs. Ordinary host
registrations remained unmodified. No device registration was silently
converted to host memory.

With only explicit DMA-BUF registration, both GPU MRs were created but
the first actual SDK write failed with local protection error (vendor
error 83). The device virtual base used by the NIC is the registration
IOVA, whereas libibverbs' DMA-BUF MR metadata addr is the FD offset.
This difference was observed locally (offset zero for both actual MRs).
See [rdma-core verbs implementation](https://github.com/linux-rdma/rdma-core/blob/master/libibverbs/verbs.c)
and [MR registration documentation](https://github.com/linux-rdma/rdma-core/blob/master/libibverbs/man/ibv_reg_mr.3).

A second isolated, explicit experimental version exposed the actual
registered IOVA to the SDK view and restored the original provider field
before deregistration. The actual DLSlime RDMAEndpoint host control still
passed; each declared HBM region was registered exactly once through
DMA-BUF; both directions and both lengths (64 KiB and 1 MiB) passed
actual SDK completion, full bytes and untouched boundary checks.
Process exit 0 and both cards idle. A complete internal source and
normalized evidence package was retained privately for authorized
reproduction. No shim or private adapter is shipped/enabled by GPUStack.

**Production follow-on:** add an explicit DMA-BUF registration API and
a separate IOVA field in DLSlime's owned memory-region abstraction, not
LD_PRELOAD or mutation of provider metadata. Bind FD/offset/size/IOVA,
device ID and generation to the region; retain FD/MR and device allocation
until all operations drain; never silently fall back to a pointer MR or
staging. Test host registration unchanged, exact and wrong-region inputs,
FD lifetime, stale handles, actual write and loss/cleanup before integrating
a dedicated GPUStack execution profile. A real vLLM KV connector operating
on device buffers, container-safe NIC assignment, cross-host GPU DMA,
and the official BW150 DLInfer stack are still separate unverified gates.
