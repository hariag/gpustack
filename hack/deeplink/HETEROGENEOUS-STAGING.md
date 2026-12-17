# C500 Prefill → RTX PRO 6000D Decode: review-only contract

The typed contract is not live evidence. It defaults to absent. The server
refuses it even during plan-verified admission; preview provides no plan or
commit token. No public backend, recipe, cache option or scheduler capability
is added. Existing homogeneous PD deployments are unchanged.

- C500/MACA Prefill and RTX PRO 6000D/CUDA Decode with vLLM 0.30.0 on both.
  Use immutable OCI child-manifest references, not image tags or image config
  IDs. The NVIDIA digest maps to the official linux/amd64 image
  `vllm/vllm-openai:v0.30.0-ubuntu2404`.
- Qwen3-0.6B weight and tokenizer content digests, FLASH_ATTN, FP16 model/KV,
  LBHNC, block size 16, TP=1 and NIXL READ define the initial test envelope.
  CPU-staged UCX TCP only; do not infer direct GPU transfer or RDMA. Keep
  NIXL handshake validation and fail-on-KV-load enabled.

## Required before activation

1. **Server-verified evidence, not request JSON.** Bind authenticated, distinct
   worker identities, observed accelerator/runtime/driver, verified image
   digests, measured weight/tokenizer content, effective layout and strides,
   compatibility hash, and the configured network path to the profile revision.
   Refuse stale evidence and changes to any bound value. Verify Decode received
   nonzero remote KV on completed requests, no failed load or recompute, and
   deterministic output against the same-model baseline. No verifier is
   included or simulated here.
2. **Role-specific launch and scheduling.** Resolve approved per-role
   pool, image, parameters, and network settings without changing the ordinary
   single-vendor PD solver. Fail when either role has no verified candidate.
   Recheck all bound values at plan commit and worker launch before allowing
   serving or exposing this profile for discovery.
3. **Routing and LMCache.** Exercise Decode loss and fail-closed behavior.
   For KV-aware routing, use two Prefills, tally placement and actual warm
   prefix hits against round-robin. Independently verify LMCache store/retrieve
   counters, then validate its combination with NIXL. Do not infer either
   result from same-host C500 PD or standalone LMCache.

## Internal artifact review helper

`gpustack.server.pd.deeplink_artifacts.review_role_artifacts` is a pure
review projection, not called by routes, the scheduler or the worker.
The allowlist is empty by default and contains no actual C500 registry entry.
A lab-reported OCI config ID cannot be substituted for a registry-verified
child-manifest reference. Plain and LMCache-composed reviews are separate,
each tied to the digest of the full role profile. The Decode image must have
a reviewed correction: an immutable derived image or an immutable managed
overlay. The review also binds effective loaded library bytes and, for
composed Prefill, the layout-adapter digest.

For caller-supplied facts, the helper checks matching compatibility digests,
a five-minute observation window, current worker generation and disjoint
workers. Future caller code must authenticate facts, obtain the current
generation from the authoritative worker store, and verify successful
cross-host inference receipts independently. Fixture facts are not evidence.
The only output is a review projection using native `PDImageArtifact` with
a digest-pinned pull reference, plus overlay and worker identity metadata; it
does not create a deployment plan, set a feature flag or issue a token.

## Internal per-role launch preview

`preview_reviewed_deeplink_launch` first calls the read-only artifact reviewer
with the exact current-generation role observations and approval records.
Without both corrected and current matches it yields no preview. It projects
two native `PDResolvedRole` values, following the vLLM worker's explicit
`["vllm", "serve"]` entrypoint convention, with exact reviewed digest-pinned
pull references and separate overlay/worker binding metadata. The plain
variant renders NIXL READ with CPU buffers on both roles. The composed
variant disables HMA and native prefix caching on both roles and enables
LMCache CPU offload only on Prefill. No user CLI/env overrides are accepted
and no handshake check or fail-on-KV-load policy is bypassed.

The result is for internal 1P1D review only. It deliberately leaves model
path, ports, worker address and network device as unresolved managed slots.
The engine's effective KV layout and HMA still require observed verification,
not merely argv inspection. The helper is not wired to any API, preview
token, scheduler, worker launch, gateway, or public recipe. It does not
implement multi-Prefill event routing, mounted overlay verification,
readiness, isolation or rollback. To connect it later, authenticate and
scope a server-owned worker receipt, confirm matching immutable artifacts
and underlying model files, bind managed network and artifact slots to the
same worker generation, and independently verify end-to-end request bytes
and correctness before lifting the existing admission refusal.
