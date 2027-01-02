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

## Isolated executable comparison

`kv_lab.py` is a separate synthetic process runner. It starts **no listening
HTTP API** and cannot accept arbitrary prompts. Use a recent checkout of this
review branch and the sidecar's pinned requirements plus the exact pinned
DLRouter source from the Dockerfile. It is not the image's entrypoint. Invoke:

```bash
python hack/deeplink/kv_lab.py --config /path/to/lab.json --mode rr --count 8
python hack/deeplink/kv_lab.py --config /path/to/lab.json --mode aware --count 8
```

```json
{
  "model": "Qwen3-0.6B",
  "model_generation": "exact-approved-model-weights-and-runtime-generation",
  "renderer_fingerprint": "verified-renderer-tokenizer-template-and-release",
  "renderer_url": "http://127.0.0.1:18100",
  "block_size": 16,
  "prefill": [
    {"worker_url":"http://127.0.0.1:18101","tunnel":"tcp://127.0.0.1:15571","epoch_topic":"prefill-a-unique-start-epoch"},
    {"worker_url":"http://127.0.0.1:18102","tunnel":"tcp://127.0.0.1:15572","epoch_topic":"prefill-b-unique-start-epoch"}
  ],
  "decode": ["http://127.0.0.1:18103"]
}
```

1. Establish fixed, authorized loopback forwards for the renderer, two
   Prefill HTTP endpoints, Decode HTTP endpoint and two ZMQ PUB sources.
   Use authenticated private transport, preferably a private engine OS
   socket (e.g. vLLM `endpoint` set to
   `ipc:///operator-owned-private-directory/prefill-a.sock`) exposed to
   the operator through a verified SSH stream-local forward. Keep the local
   machine restricted to trusted operators; loopback alone does not
   authenticate a publisher against other local users. Do not expose
   worker HTTP, renderer or PUB endpoints publicly. Use unique topic
   values for every actual publisher startup and copy them into the config.
   Enable automatic prefix caching and vLLM 0.30 GPU KV events as above.
2. Match exact model, tokenizer, chat template, DP/rank, block size, dtype
   and rendering options. Warm/scoring tests intentionally reject
   non-canonical chat token IDs. Keep host clocks synchronized within the
   lab gate's five-second event age budget. First verify that P/D NIXL
   still exchanges KV over the real worker data network behind the HTTP
   forwards: renderer/PUB control tunnels are not the KV data path, and
   the adapter never replaces native handoff metadata with a tunnel.
3. Both modes seed the same built-in synthetic chat on P2 alone using a new
   per-run cache salt. The aware run waits for live ZMQ evidence that
   independently rendered IDs match P2's GPU cache and verifies there is
   no matching P1 hint before traffic. The runner counts P and D choices
   using the local router's observer; it never dumps event data, tokens,
   prompts, salts, or completion bodies. With 8 successful requests, expect
   RR P1/P2 = 4/4 and aware P1/P2 = 0/8, with identical independent Decode
   selection. A process error, cold/expired feed or any transport rejection
   is not a successful aware run. There is no replay/rejoin logic.
4. For real acceptance, record vLLM prefix cache counter deltas per
   Prefill and the Decode NIXL byte/failure and client response counters
   for the comparison runs. Route placement is **not itself** a measured
   engine hit or transport speed-up; protect this test from unrelated
   traffic. Repeat choosing one healthy D for both phases first. Add D2
   only after the single-D result to isolate the Prefill policy.

The Python lab subscriber checks actual ZMTP multipart traffic, exact
unique topics, bounded frame size, unsigned sequence and source clock; it
invalidates rather than reconnecting across a transport break, stale event
or sequence gap. Its socket and renderer accept only explicit loopback
targets (no proxy or redirect). Source identity still depends on the
operator-owned verified transport and pinned configuration; no attestation
or production service discovery is implied.

Cloud fixtures exercise ZeroMQ TCP handshake and event delivery through a local
byte-preserving relay, plus the fixed renderer's request/response contract.
They do not represent vLLM publishers, model outputs, or actual GPUs.
