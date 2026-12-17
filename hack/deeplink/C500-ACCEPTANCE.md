# MetaX C500 hardware acceptance (review-only)

## Outcome

The draft DeepLink router ran a real Qwen3-0.6B model on MetaX C500 with the vendor vLLM backend. The second configuration passed same-host 2 Prefill + 1 Decode (2P1D) and independently passed standalone LMCache CPU offload. This does not register a selectable GPUStack backend or validate production deployment.

| Check | Result | What it proves |
| --- | --- | --- |
| Plain Qwen3-0.6B single-card, DLRouter | One JSON and one SSE response | Real inference; SSE emitted content and a complete terminal event. |
| First 2P1D run (vendor default UCX protocol selection) | Prefill returned its initial response, then crashed in the UCX TCP software-RMA reply; Decode reported remote disconnect and gateway returned 502 | NIXL compatibility handshake alone did not prove transfer. The request failed closed; no local recomputation was accepted. |
| Reviewed 2P1D run | 6/6 requests, two Prefills handled 3 each and Decode handled 6; 6 NIXL transfers totaling 119,275,520 bytes (113.75 MiB); failed transfers and notifications both 0 | The Decode engine received KV over the live NIXL path. Normal and streaming responses both worked. |
| Standalone LMCache, with vLLM's native prefix caching disabled | One 923-token cold prompt: 0 hits and 768 tokens stored. Three identical warm prompts: 768/923 tokens retrieved on each (83.2%), 2,304 tokens in the external prefix-hit counter | CPU KV offload and reload were actually used, not inferred from repeated successful HTTP responses. |

The second run explicitly enabled the UCX protocol selector and also changed isolated shared memory from 1 to 4 GiB. The result validates this configuration, not a claim that either change alone explains all failures. Vendor-image `ucx_info -f` reported `UCX_PROTO_ENABLE=n` without override. The [pinned llm-d MetaX reference overlay](https://github.com/llm-d/llm-d/blob/13a04ccf05e5b5b999b697a7bdcc09c77d158036/guides/pd-disaggregation/modelserver/metax/vllm/base/patch-prefill.yaml) explicitly sets the selector to `y`.

## Reproduction profile

- MetaX C500 (64 GiB), kernel driver 3.4.4, MX-SMI 2.3.4; pinned installed vendor **image config ID** `sha256:a91e44feb27e1f57289037f5eb22e3fbf0b623d7e99cd167ca16d4bccc34ef86` (not a registry manifest reference). Vendor vLLM 0.30.0, CUDA-compatible MetaX Torch 2.10.0, `mixl` exposing `nixl`, LMCache 0.5.4+maca.
- Exact router implementation: `hack/deeplink/router.py` Git blob `816dafa7141676f58d63e297059de0259229e80f` with DLRouter source commit `4f902a862efd9aa02e0d7b284c935082e3861021`. The router itself did not receive GPU devices.
- Use already pinned local Qwen3-0.6B weights; `model.safetensors` SHA-256 `f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b`. Run engines with `--dtype float16 --max-model-len 4096 --max-num-seqs 4 --gpu-memory-utilization 0.20 --enforce-eager` and offline Hugging Face/Transformers settings.
- Bind direct engine, router and side-channel endpoints to loopback. Use distinct side-channel ports per PD engine. Assign one previously idle C500 device to each engine; only the three PD workers share the deployment's side-channel reachability, not model state.
- Both PD roles: `UCX_TLS=maca_ipc,maca_copy,tcp`, `UCX_PROTO_ENABLE=y`, isolated `/dev/shm` 4 GiB, native vLLM prefix caching enabled, `kv_connector=NixlConnector`, and `kv_load_failure_policy=fail`. Use `kv_producer` for Prefill and `kv_consumer` for Decode. No upstream request is accepted as successful merely because Prefill returned HTTP 200.
- Standalone LMCache on a separate GPU and single-engine route: `kv_connector=LMCacheConnectorV1`, `kv_role=kv_both`, `LMCACHE_LOCAL_CPU=True`, `LMCACHE_MAX_LOCAL_CPU_SIZE=2.0`, `LMCACHE_CHUNK_SIZE=256`, and `--no-enable-prefix-caching`. Check LMCache store and retrieve logs and the external cache counters against exact cold/warm request counts.
- Run one short JSON request, one short SSE request, and four identical long prompts. Read metrics before and after: `vllm:nixl_bytes_transferred_{count,sum}` and `vllm:nixl_num_failed_transfers_total` on Decode, and `vllm:external_prefix_cache_hits_total` on the separate LMCache engine. Cross-check request counts on both Prefills and Decode. Save client observations and metrics before cleaning up. Use health checks separately from measured workloads.

## What remains open

This is a tiny same-host compatibility experiment, not a throughput/SLO benchmark or proof of direct GPU-to-GPU transport versus a staged transport. It does not validate cross-node PD, a cache-event-aware routing policy, combined PD + LMCache, SGLang, production failover under sustained load, or the full GPUStack catalog, gateway, Playground, Prometheus or Tempo path. Do not advertise those combinations on the basis of these checks.

## 2026-12-17: physical C500 → RTX PRO 6000D comparison

**Scope.** Two C500/MACA prefill workers and a single 6000D/CUDA decode worker on different hosts. Qwen3-0.6B, identical local weights and tokenizer, vLLM 0.30.0, FP16, FLASH_ATTN, LBHNC, 16-token blocks, TP=1, NIXL READ, CPU-buffered UCX TCP. This is not direct GPU memory RDMA, a production performance benchmark, or a GPUStack-managed deployment.

| Experiment | Verified result |
|---|---|
| NVIDIA single-engine independent reference | Four deterministic requests: short JSON, short SSE, two long prompts. |
| Cross-host PD | Four exact output matches against reference. Decode recorded 3,670,016 / 3,670,016 / 60,555,264 / 60,555,264 bytes (122.5 MiB total); no transfer or notification failure-counter increase. Native compatibility hash validation passed for both Prefill peers. |
| Round-robin, 8 synthetic warmed-prefix requests | P1/P2 = 4/4; D1 = 8, results 8/8. Actual prefill counters, excluding the warm seed: 6,832 hits / 7,912 queried tokens (86.35%). |
| KV-aware, same workload with a fresh scope and P2-only warm seed | P1/P2 = 0/8; D1 = 8, results 8/8. Eight authoritative live residency preferences; actual prefill counters 7,808/7,912 (98.69%, +12.34 percentage points). These are controlled synthetic warm-prefix results, not a general cache hit rate. |

A cold long request took 70.229 seconds end-to-end; the other long request took 2.933 seconds. Do not infer a latency or throughput improvement from these examples. The scoped router consumed events from only the two trusted synthetic pub feeds and used the exact engine renderer. The vendor emitted the enum `full_attention`; the narrow local compatibility shim recognizes it only as the explicit full-attention spelling, while maintaining scope, salt, layout, event-sequence and freshness checks. The lab used private IPC and loopback forwarders, not a LAN PUB listener.

**Network initialization diagnosis.** On 6KD's kernel 5.15.0-208, a direct route-dump read showed the final IPv6 routes and `NLMSG_DONE` joined in one datagram. The pinned NIXL/UCX combination blocked while waiting for another datagram. This is consistent with [OpenUCX #12070](https://github.com/openucx/ucx/issues/12070). The [official UCX 1.23.0 release](https://github.com/openucx/ucx/releases/tag/v1.23.0) still reproduced this on the host. A container-only, checksum-pinned 1.23.0 runtime plus a minimal local UCS fix to check all valid headers in one route datagram resolved the agent and decoder startup; the proof used the same pinned vLLM image, verified only one effective UCP library, and did not alter host networking or turn off IPv6. Exact fix need not be applied to a UCX library independently verified to contain the upstream correction.

**Do not advertise native support yet.** The GPUStack profile is default-off and fail-closed. The bench used detached, operator-pinned workers, not a server-verified deployment. Keep immutable image/artifact verification, per-role scheduling, deployment-generation attestation, telemetry, and release validation as separate gates. No SGLang, production failover, shared LMCache, GPU-direct/RDMA, or multi-tenant deployment has been accepted here.

**Composed LMCache correctness control (work in progress).** A deliberately inconsistent HMA configuration was rejected by the stock NIXL compatibility hash. Aligning HMA off for this full-attention-only model then passed the cold request. The old LMCache layout helper silently fell back to NHD on this vLLM runtime: a warm request retrieved 512 tokens and transferred KV, yet returned empty content. That configuration failed acceptance. A staged compatibility adapter resolving the actual vLLM layout is under test; neither metrics nor HTTP codes alone establish successful warm reuse.
