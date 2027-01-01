# DeepLink heterogeneous GPUStack integration gate

## State

The physical C500 → RTX PRO 6000D path passed plain PD, event-aware routing A/B, and a separate NIXL + LMCache configuration. These were detached engineering experiments, not GPUStack lifecycle or UI acceptance. Keep public discovery and the scheduler disabled until the integrated artifact passes the following gates. See [measured evidence](C500-ACCEPTANCE.md).

## Launch and evidence contracts

| Profile | Prefill | Decode | Gate |
|---|---|---|---|
| `plain` | C500, pinned vendor image, NIXL READ producer | 6000D, pinned vLLM image plus verified UCX runtime, NIXL READ consumer | Equal effective model, tokenizer, dtype, layout, block size, TP, attention backend and HMA state; strict compatibility check and fail-on-load. |
| `kv-aware` | Two verified Prefill instances with independent authenticated local-GPU residency feeds | Same as plain | Prefix affinity uses exact renderer, trusted scope/salt, role, publisher generation and fresh contiguous events only. Invalid or missing evidence falls back to separate Prefill round-robin; missing Decode fails closed. |
| `nixl-lmcache` | C500, verified LMCache layout adapter and CPU-local LMCache under MultiConnector + NIXL READ producer | Dedicated 6000D consumer, HMA and native prefix-cache settings matching this full-attention test profile | Require actual negotiated LBHNC and the compatible HND alias in the tested runtime, GPU-native prefix caching off for attribution, exact warm outputs, positive cross-node bytes, actual LMCache retrieves and no new failure counters. No mixed/SSM model admission with HMA off. |

- Match each role to its own approved pool, immutable artifacts, worker identity and generation. Do not use the stock NVIDIA pull digest by itself as evidence: the passing test required a container-scoped corrected UCX runtime. Ship that as a pinned derived image or a platform-managed signed manifest for the immutable overlay, with the effective loaded library digests and version observed by the worker. Apply the same rule to the LMCache layout compatibility change.
- Publish no shared test UCX ports, renderer endpoints, or KV-event sockets. Accept only the assigned peers on an isolated compute network. Keep CPU-only router resources independent of GPU jobs. Bind each evidence receipt to deployment/generation, hardware runtime, role, exact model and artifact hashes and effective runtime settings. Reject stale or user-supplied substitutes.
- Extend the existing role-aware planning path rather than relaxing the homogeneous solver. Model-instance creation, plan verification, admission, restart, and ready status all recheck the bound evidence. A healthy router alone does not make a model ready. On role loss, drain an authorized binding, invalidate its KV evidence and refuse requests without a healthy compatible pair.

## Merger and acceptance checklist

1. Assemble and verify immutable CPU router and role runtimes from the tested versions; prove an isolated clean start from the pinned artifacts, no workstation-local mount dependency. Route-dump checks are read-only; never change host IPv6 as a recipe action.
2. Implement worker-side evidence collection and server-side validation. Use bounded TTL, monotonic generation replacement, and independent health/effective config checks for each role. Unit-test wrong family, cross-scope credentials, stock-only UCX, stale evidence, mismatched HMA/layout, and failed registration.
3. Create the review-only model through the real GPUStack API. Confirm that scheduling selects the right hardware roles, the UI observes pending/ready and errors truthfully, then call that same deployment through the gateway and Playground. Compare JSON/SSE against the independent reference, read actual remote KV bytes, and force Decode removal to verify fail-closed behavior without unauthorized recompute.
4. Repeat the exact plain, event-aware 2P1D, and LMCache CPU-local observations above. Collect per-role worker inventory, Prometheus counters, request correlation, and warm correctness separately. The successful experiments do not imply shared cache across hosts or all three options combined in one production pool.
5. Only after end-to-end acceptance, add gated API/catalog discovery and a role-capability UI. Show actionable reasons when the artifact or topology cannot be verified; keep unsupported combinations absent, not merely disabled in a demo page. No comparison should claim GPU-direct/RDMA, SGLang or production performance from the current evidence.
