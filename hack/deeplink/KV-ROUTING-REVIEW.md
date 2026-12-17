# DeepLink candidate: Prefill-only KV affinity, vLLM 0.30

This branch adds a fixture-tested seam, not an active product feature. The
regular CLI/image startup and the GPUStack catalog use the original
role-local round-robin. Enable the candidate only by constructing
`create_app(..., prefill_routing=PrefillRouting(...))` from a trusted launcher.
Never make this an HTTP option. Use an authenticated single-tenant,
single-model-generation private sidecar. Requests outside the tiny basic-text
allowlist keep their original body and normal round-robin.

## Same-model live gate

- Use at least **two comparable Prefills and one Decode**, initially on
  already-validated NIXL hardware. For this candidate use single-rank,
  single-full-attention-group text-only words and the same exact weights
  commit, dtype, model generation, token IDs, tokenizer revision, chat
  template, and `--block-size` on both Prefills. Keep NIXL producer / consumer
  configuration and required transfer unchanged. Decode selection remains
  independent even on a warm Prefill hit.
- Enable prefix caching and publish events on each **Prefill** with upstream
  vLLM v0.30.0:
  `--enable-prefix-caching --kv-events-config '{"enable_kv_cache_events":true,"publisher":"zmq","endpoint":"tcp://*:5557","replay_endpoint":"tcp://127.0.0.1:5558","topic":"prefill-A"}'`.
  This example binds the publisher across its network namespace. **Do not
  expose the port**: place the subscriber on an authenticated isolated
  interface, or terminate a secured link/local relay. Give each worker a
  distinct trusted endpoint and topic, and fence by verified process epoch,
  deployment, worker identity and rank. Event frames carry token IDs and
  salt; never log or persist payloads. Prefer full SHA-256 event hashes
  (do not opt into the legacy integer truncation).
- A v0.30 publisher sends `(topic, seq_u64_big_endian, payload)` and the
  replay peer sends a multipart reply stream after receiving a sequence.
  A replay completion marker is not an event. The subscriber must validate
  the authenticated source/topic, preserve ordering, and pass only sequence
  and payload to `apply_frame` on the app's event loop. Begin a fresh
  authenticated process epoch via `begin(epoch)`. On missed sequence,
  disconnect, expiry, worker readiness loss or lost identity, disable hints.
  Current index does not re-enable the same publisher epoch after a gap
  or expiry; replay/rejoin reconciliation is explicitly not implemented.
  Do not refresh liveness with artificial empty events.
- Implement `CanonicalRenderer` against an internal `vllm launch render`
  replica or internal serving renderer with `--enable-scale-out`.
  Route render calls only to fixed URLs: `/v1/chat/completions/render`
  and `/v1/completions/render`. Verify that the returned `token_ids` are
  exactly what each Prefill used, including chat templates and special token
  settings; provision a trusted renderer fingerprint from the known pinned
  renderer configuration, not user metadata. Return `CanonicalPrompt` only
  after parity and identity verification. Use a single server-assigned
  `cache_salt` bound to tenant/deployment for scoped test requests; vLLM
  publishes it on the first block's extra keys.
- Run the same mixed trace twice: warm a distinctive prefix on one Prefill
  only, then run ordinary role-local RR versus event-aware Prefill routing.
  Capture actual per-worker routing, engine prefix hits and total queries,
  matches after eviction/reset, and positive Decode-side NIXL bytes for the
  same request IDs, with no recompute/remote-load error. Compare cold, warm,
  no evidence, stale, eviction and concurrent requests using the same
  prompt corpus. Native prefix caching alone or LMCache hits do not prove
  KV-aware routing. A live run also separately records TTFT/throughput and
  compares against RR; this branch makes no performance claim.

Fixtures use the exact original DLRouter P/D executor and real loopback
HTTP servers. One of two Prefills gets all four warm requests versus 2/2
under RR, while two Decode workers stay 2/2 and receive validated
handoff metadata; fixture streaming reaches the terminal marker. The
fixture workers and synthetic event feed are not GPU/hardware proof.

Pinned references: [vLLM event config](https://github.com/vllm-project/vllm/blob/v0.30.0/vllm/config/kv_events.py),
[wire definitions](https://github.com/vllm-project/vllm/blob/v0.30.0/vllm/distributed/kv_events.py),
[renderer](https://docs.vllm.ai/en/v0.30.0/serving/online_serving/renderer/).
