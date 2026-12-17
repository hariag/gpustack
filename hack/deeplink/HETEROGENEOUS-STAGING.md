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
