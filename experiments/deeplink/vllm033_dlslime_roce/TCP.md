# Optional DLSlime TCP host-staging experiment

The existing RoCE path, default connector behavior and Worker/Server code remain unchanged. This optional isolated helper runs a one-shot DLSlime `TcpEndpoint` transfer when a host has no RDMA device. It keeps the same model offer, attempt, layout, SHA and armed receiver contract. It is CPU host staging, not GPU direct, RDMA, LMDeploy, DLInfer, or a production route.

Use the official DLSlime 0.1.22 x86_64 wheel matching the sidecar interpreter. Published SHA-256:
`cp310: 9d909487139513803237f9a071ed1085cc599e9fa4c2cf2d1e93234b6af50cbd`;
`cp312: f5124396e5e11542ebb628a3a9b2457bbe63288a55ce13640212fdaca5514b77`.
Source/release implementation: [official TCP transport documentation at v0.1.22](https://github.com/DeepLink-org/DLSlime/blob/v0.1.22/docs/src/guide/tcp-transport.md), [official package files](https://pypi.org/project/DLSlime/0.1.22/#files).
The wheel may need `libibverbs.so.1`, `libnl-route-3.so.200`, `libnl-3.so.200` and `libnuma.so.1` to load even in TCP mode. Resolve missing userspace libraries in the sidecar environment only. No RDMA drivers, host package installation, privileged container or NIC reconfiguration are required for this test. Raw TCP has no data confidentiality; use an explicitly authorized, isolated network between trusted endpoints and do not expose a public socket.

1. Use the existing `plugin/` modules and matching model/FP16 manifests on isolated TP1 vLLM 0.33 workers. Observe registered attention groups, exact tensor axes/dtypes/strides and enforce the original `TensorCodec` predicate without modifying it.
2. Start `lab/model_transfer_tcp_bound.py source <local IPv4> <expected peer IPv4> <private control dir> <producer staging dir>` and the same script for `sink` under a bounded one-shot deadline. The bind is never wildcard; use distinct current work directories. Exchange authenticated `descriptor.json` as `peer.json` out of band. Both current TCP `ready.json` files must have the identical role-bound pair.
3. Run `lab/build_tcp_control.py` with both readiness files, the real Prefill response and an empty output path. Deliver the same `go.json` to both peers, `stale-arm.json` to source, and `permit-recv.json` to sink. Deliver the sink's exact arm only after its native receive is posted. Send model bytes exclusively via the TCP sidecars, never the JSON control channel. Require actual receive completion, digest and receipt on both sides before passing the Decode JSON to its real worker.
4. Observe standalone versus remote output, actual external token consumption and no unexpected local recomputation. For a bad-input control, send a corrupted offer digest in the isolated test: Decode must reject, then independently confirm standalone remains healthy. The `--smoke-short` sidecar option is only for synthetic 4096/8192-byte transport preflight; it is unsupported by the model transfer control helper. Do not pass such a result off as model KV acceptance.

Preflight evidence: official CPU wheels ran in CPython 3.10/3.12 in separate local processes, with 5,505,024 and 7,340,032 bytes byte-for-byte and verified ready/arm gating. Separate physical C500↔6KD CPU sidecars over ordinary TCP verified 4096 and 8192 bytes, matching receipts and stale-arm rejection, with no GPU allocation or model service interruption. The preflight is transport/loader evidence, separate from the model-level result below.

## Real model acceptance: MetaX C500 Prefill → NVIDIA RTX PRO 6000D Decode

Tested 2026-12-22 with Qwen3-0.6B, vLLM 0.33.0 on each endpoint, one physical accelerator per endpoint, TP1, FP16, and the existing external KV connector from `3c46494ff73efbad0e714073958d574f21ed0bc0`. Both workers used matching checkpoint, tokenizer and config files (joint manifest SHA-256 `bd110930cd40c129478aa514f0dc559a64e9366e9d66b0fb400896d968625201`). The two engine ABIs were separately pinned and checked:

| Component | Prefill | Decode |
|---|---|---|
| Engine interpreter | CPython 3.12.11 | CPython 3.12.16 |
| Accelerator build | PyTorch 2.13.0+metax3.10.1.3 / MACA | PyTorch 2.14 / CUDA 13.0 |
| Engine userspace glibc | 2.35 | 2.41 |
| Transport | CPython 3.10 host sidecar / official DLSlime 0.1.22 `TcpEndpoint` | same |

With a synthetic 49-token prompt and 2 deterministic output tokens, remote Decode returned HTTP 200 and the same completion as both standalone engines. Both transport receipts and both staging digest checks matched for **5,505,024 bytes**. Decode counters increased by **48 externally transferred prompt tokens**, **1 locally computed prompt token**, and **0 local cache-hit tokens**. A separate fresh attempt with a corrupted offer digest returned HTTP 500 with no increase in either external transfer or local compute; a fresh standalone probe afterward still matched. This is a correctness check, not a throughput or latency benchmark.

For repeatability, start and warm Decode first. Observe the actual producer's 28 FP16 registered attention layers and accept them through the unchanged layout gate. Start the source and sink sidecars and establish their current role-bound readiness before each fresh Prefill. Use the lab probe with `--tokens 49`; capture both receipts, confirm the original offer still has more than 3 seconds of its default 20-second lease, and dispatch Decode immediately. Do not wait for another transfer, rewrite timestamps or reuse a spent attempt. Run the negative control with its own attempt and use fresh before/after Decode counters for each. Keep distinct private control/staging directories and remove the staged KV after collecting the receipts.

The first model trial staged valid bytes, but Decode was invoked after the original lease expired and correctly refused it. The successful trial preconnected both sidecars before Prefill and called Decode separately for each attempt. No lease or loader acceptance was relaxed. This run proves **C500 Prefill → 6000D Decode** via DLSlime TCP host staging. The separate reverse run is recorded below. Neither run proves C500↔BW150 model transfer, GPU-direct/RDMA, LMCache-aware routing, GPUStack native deployment, or an all-DeepLink engine.

## Reverse trial: NVIDIA RTX PRO 6000D Prefill → MetaX C500 Decode

The same model, dtype and connector started on real GPU devices in the opposite roles. The C500 consumer registered all 28 layers with the same layout fingerprint. The same authenticated TCP control ordering left 15.074 seconds on the original 20-second lease at real Decode dispatch. Both endpoints staged 5,505,024 bytes with matching SHA-256 and independent source/sink receipts. The C500 Decode request returned HTTP 200, 49 prompt tokens and 2 output tokens, and matched both standalone outputs.

**Initial attempt was a partial pass, not complete acceptance.** The reverse trial used an incorrect fixed host-to-directory mapping in its post-response verification. An unrelated lookup failed after the HTTP response, so we did not capture the post-request metric delta or run the bad-digest inference control. The temporary GPU worker was stopped and the original service started again. The existing engine log contains a baseline /metrics request, not a post-request scrape. Do not infer 48 consumed tokens from the transfer receipt alone.

[The corrected evidence helper](lab/record_tcp_evidence.py) resolves each stage path against the current producer/consumer endpoint map and durably records the counter snapshot before either optional path/hash post-check. The isolated cross-host TCP replay verified each real 8,192-byte staged payload at the correct endpoint and preserved *synthetic* counter snapshots under both correct and corrupt digests. That reproduces the harness fix, not the missing GPU counters. For a complete hardware retest, compare C500 Decode counters before and after the separately scoped positive and bad-digest requests, require external=48/local=1 on the positive request and no new external or local compute on the negative request, and verify a fresh standalone request still succeeds.

### Corrected reverse model retest: complete

On 2026-12-22 a fresh, independent hardware retest reproduced the reverse path using the same Qwen3-0.6B model, TP1/FP16 and both pinned vLLM 0.33.0 engine ABIs. Both sides reverified the three-file model manifest and 28-layer layout. A fresh per-attempt pair was established before Prefill, and Decode was dispatched immediately. The original 20-second lease still had 18.611 seconds on the positive attempt and 18.446 seconds on the separate negative attempt; no lease was extended.

| Case | Actual C500 result | Delta external KV prompt tokens | Delta local prompt compute | Delta cache hits |
|---|---|---:|---:|---:|
| Fresh positive | HTTP 200; 49 prompt / 2 output tokens, completion matched both standalone engines | 48 | 1 | 0 |
| Separate corrupted-offer digest | HTTP 500; no fallback compute | 0 | 0 | 0 |
| Standalone after rejection | HTTP 200; completion still matched | not a remote request | not compared | not compared |

Both attempts delivered 5,505,024 bytes through the official DLSlime TCP sidecars, with independently verified source/receiver receipts. Counter snapshots were saved before per-endpoint hash verification. The positive and negative snapshots were identical after the second request, as expected, and matched the isolated engine’s actual counters (48 external, 50 local cumulatively; the standalone baseline contributed the first 49 local tokens). This is correctness, not performance or production readiness.

**Matrix boundary:** C500↔6000D model P/D is verified in both directions via TCP **host staging**. C500↔BW150 remains CPU transport only; neither full DLInfer nor RDMA/GPU-direct was exercised in these runs.

## C500 ↔ BW150 direct CPU transport preflight (no model dispatched)

Both machines ran the official DLSlime 0.1.22 wheel for their **host** Python ABI: C500 CPython 3.10.12/glibc 2.35 with extracted userspace libraries in an isolated directory; BW150 CPython 3.12.3/glibc 2.39 with the host’s existing userspace libraries. No packages were installed. The two machines used an ordinary direct TCP route on their private bonded interfaces. The separate authenticated control channel exchanged one-shot descriptors; no data-plane encryption is claimed.

| CPU-only direction | Payload checked byte for byte | Elapsed after preconnection to both receipts |
|---|---:|---:|
| C500 → BW150 | 4,096 B | 2.126 s |
| BW150 → C500 | 8,192 B | 2.296 s |

Every endpoint used its current role-bound readiness pair. The bad/stale receive arm was rejected before transfer; the current arm appeared only after the native receive was posted. Both peers returned matching independent receipts, and the destination bytes matched the sender. This is a small transport and lifecycle preflight, **not bandwidth**, model P/D, RDMA, GPU-direct, or LMCache. Neither GPU nor Docker was needed on BW150, and the existing C500 service still returned HTTP 200 after cleanup.

For a future real model test, coordinate with the BW150 GPU and runtime owner. Independently confirm the immutable model/tokenizer/config manifest, the actual registered FP16 tensor layout and isolated worker route on both hosts, a healthy standalone baseline and readiness, then preconnect before every fresh Prefill. Complete the metrics and corrupted-offer checks separately for each direction. On C500, prepare a bounded maintenance scope with the original service's exact container/configuration, a readiness and real completion check before and after, and immediate restoration on trial failure or expiry. The previous C500 cold restart took about 4 minutes 47 seconds from original-container start to verified readiness and actual inference. Treat that as an observation, not a recovery deadline.
