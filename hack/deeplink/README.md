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

## Staged GPUStack launch contract

`staged_router_profile(image)` accepts a digest-pinned CPU router image and
uses the existing GPUStack launch schema. It declares repeated Prefill and
Decode arguments, `/health`, and restart-on-membership rather than a mutable
router API. A changed Worker address or engine restart identity invalidates
its snapshot. The image supports both explicit executable override and
the inherited GPUStack wrapper, with no GPU or model mount required by
the sidecar itself.

The staged profile is not registered in the product catalog. The launch
tests exercise GPUStack command generation and recovery, and optionally
start the real sidecar against mock HTTP engines before and after a
Prefill replacement. Set `DEEPLINK_ROUTER_TEST_PYTHON` to the isolated
interpreter with `requirements.txt` installed and
`DEEPLINK_ROUTER_TEST_SOURCE` to the extracted, pinned DLRouter source
before running `pytest hack/deeplink/test_gpustack_profile.py` from the
GPUStack checkout. This does not build an OCI image or test an actual
gateway, GPU engine, KV transfer or LMCache.

## vLLM KV-event loopback lab

`kv_lab.py --config <private-config.json> --mode aware --count 8` compares
against `--mode rr` on the same Prefill and Decode processes with an independent
cache salt per run. The default `subscriber_mode` is `connect`, for a
pre-established operator-owned local tunnel. With the verified vLLM 0.33
publisher configured to **connect** to an explicit `tcp://127.0.0.1:<port>`,
set `"subscriber_mode": "bind"` on each of the two Prefill entries. Only
numeric loopback endpoints are accepted in either direction. Use distinct
ports and process-epoch topics, and run on an isolated host. Never bind a
publisher or subscriber on a wildcard address just to make a lab connect.

The private renderer must expose the same model's canonical request tokens.
For the verified vLLM 0.33 all-in-one service, enable the documented
`--enable-scale-out` option only on the dedicated loopback lab renderer;
leave production endpoints unchanged. The lab rejects lost, stale, and
out-of-scope cache evidence. Separately capture placement, cache-token and
Decode transfer metrics and subtract direct seed requests from hit-rate
denominators. This mode is a lab input, not a GPUStack service profile,
authentication boundary, production configuration, or published backend.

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
   tuple passes. Use the verified upstream evidence below to pick the
   first test tuple; do not turn it into an enabled capability.
5. Product parity: UI only advertises verified capability tuples. Run
   through model deploy → Playground/API → metrics and trace → delete,
   proving GPU allocation/return, exactly-once intake at the gateway,
   router/P/D attributes with no prompt data, separate Prometheus hit
   counters and a complete Tempo trace on an isolated environment.

The fixture tests run real pinned DLRouter orchestration against local
HTTP workers. No test in this directory runs a C500 kernel, transfers
GPU memory, consumes a KV event publisher or accesses LMCache.

## MetaX candidate and independent acceptance

- [llm-d's C500X recipe](https://github.com/llm-d/llm-d/blob/13a04ccf05e5b5b999b697a7bdcc09c77d158036/guides/pd-disaggregation/README.md#metax)
  uses NIXL's TCP side channel and MACA transports
  (`UCX_TLS=maca_ipc,maca_copy,tcp`). Keep
  `kv_load_failure_policy=fail` on the verified engine path. NVIDIA
  transports from the old trial and RDMA are not prerequisites.
- [MetaX's successor LMCache report](https://github.com/LMCache/LMCache/issues/4833)
  records a C500X/MACA/vLLM 0.26.0 combination working with NIXL 1P2D,
  CPU/disk offload and multi-process scenarios. Its older “pending
  merge” text is superseded: the MACA self-compile
  [#4606](https://github.com/LMCache/LMCache/pull/4606) and later
  detection/Triton fix [#4907](https://github.com/LMCache/LMCache/pull/4907)
  are both merged. The latter's commit
  `21a5db10f1fc280fc7a5d59ce2660697669a0e1d` includes the former.
  Match the actual MACA SDK, vendor torch build and C++ ABI before
  building a private wheel with `BUILD_WITH_MACA=1`. Check that
  `lmcache.cuda_ops` loads and exposes the native KV-transfer entry
  points, rather than trusting a successful package import. If testing
  multi-process LMCache on this tuple, apply the reported
  `MACA_MPS_MODE=1` prerequisite and bound the registration wait.
- Record four results separately: real Decode transfer bytes; real
  Prefill KV residency and routing outcome; LMCache retrieval after an
  engine-local miss; all three together through GPUStack. Any
  incompatibility or no observed bytes/hit means that capability remains
  off. The upstream runs neither use this pinned DLRouter sidecar nor
  certify the hardware in the target lab. Do not reuse the vLLM fixtures
  as evidence for DeepLink's separate LMDeploy bridge.
