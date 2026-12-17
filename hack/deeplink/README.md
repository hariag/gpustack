# DeepLink private router: review candidate

This is the first code slice of GPUStack's DeepLink backend. It is not yet
registered in the inference backend catalog or exposed in the UI. The
sidecar runs DLRouter at commit `4f902a862efd9aa02e0d7b284c935082e3861021`,
with a deployment-local static worker set, sidecar-owned health probing,
role-local round robin and mandatory KV handoff metadata in PD mode.
GPUStack remains the authorization and metering boundary. Do not publish
the sidecar port or route clients directly to a worker.

Build with `docker build -t gpustack-deeplink-review ./hack/deeplink` (the
Dockerfile is provided for review, not evidence of a published image).
The positional deployment inputs are supplied as arguments:

* Hybrid: `--model qwen3-0.6b --port 8080 --hybrid http://127.0.0.1:18001`.
* PD: `--model qwen3-0.6b --port 8080 --prefill http://127.0.0.1:18001 --decode http://127.0.0.1:18002`.
  Repeat the Prefill/Decode flags for more workers. The default listener
  is loopback. Worker addresses must come from the GPUStack controller,
  never from request payloads. The router is currently scoped to one
  model, one deployment, one process and IP-based worker addresses.

## Remaining gates

1. GPUStack: render this sidecar from the reconciled deployment and
   attach its lifecycle, drain, generation fence and health to native
   model deployments. Route through the standard OpenAI gateway and
   Playground. Reject unsupported tuples before work is scheduled. The
   environment-specific artifact/digest must be explicit; no default
   image, no CUDA-compatible name used as proof of MACA support.
2. Hardware: record MACA driver/container ABI; run single-engine
   Qwen3-0.6B streaming and non-streaming; then real 2P1D PD with
   independently correlated worker transfer bytes and fail-closed
   behavior if the final Decode or the connector disappears. Use
   [vLLM-MetaX](https://github.com/MetaX-MACA/vLLM-metax) if the installed
   artifact supports that tuple. DeepLink's
   [MACA LMDeploy recipe](https://github.com/DeepLink-org/DLRouter/blob/4f902a862efd9aa02e0d7b284c935082e3861021/docs/heterogeneous-ppu-maca-lmdeploy.md)
   uses a different protocol and must be tested separately, not claimed
   via the vLLM/NIXL tests.
3. KV-aware routing: score only verified engine residency; use the
   engine's actual preprocessing and block identity, scope by deployment,
   tokenizer/version and authorized cache namespace, and reset state
   on restart, stale event epoch, replay gap and eviction. Fall back to
   role-local balancing on missing/unsupported feed, not a cache-hit
   claim. Contrast a warmed 2P1D test against this baseline with
   distinct engine hit / router affinity counters. Prefix-string matching
   alone is not KV awareness. No prompts in logs or metric labels.
4. LMCache: pin exact MACA/vLLM/LMCache builds. Prove offline KV store
   and reload after a local-device miss, then compose with PD and
   confirm the transport still runs. Allocate and isolate storage by
   appropriate tenant/model scope; disable this option until the exact
   tuple passes. [Upstream MACA tracking](https://github.com/LMCache/LMCache/issues/3856)
   is context, not C500 acceptance for GPUStack or evidence of combined PD
   and LMCache.
5. Product parity: UI only advertises verified capability tuples. Run
   through model deploy → Playground/API → metrics and trace → delete,
   proving GPU allocation/return, exactly-once intake at the gateway,
   router/P/D attributes with no prompt data, separate Prometheus hit
   counters and a complete Tempo trace on an isolated environment.

The fixture tests run real pinned DLRouter orchestration against local
HTTP workers. No test in this directory runs a C500 kernel, transfers
GPU memory, consumes a KV event publisher or accesses LMCache.
