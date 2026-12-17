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
