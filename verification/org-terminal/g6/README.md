# G6 Worker-local protected inference

This review change preserves the stock Worker inference route and normal authorization.
There is no public alternative route, activation setting, registration of an active
pilot, migration, or billing integration. The isolated test only injects a private
prepared call into a single authorized CPU workload.

The Worker uses a one-shot prepared record with an exact model/instance/worker,
expected restart, actual launch observation, request digest, cap inherited from the
trusted preparation path, and expiry. It buffers only a bounded final JSON result,
checks the same live launch before and after model I/O, and returns no result on a
stale or replayed attempt. The model only receives required inference framing and
the server-issued request ID; control-plane authentication is consumed by the Worker.

## Test evidence

1. In a network-none trial, the normal Worker HTTP proxy returned a CPU model response,
   15 prompt + 8 completion tokens. Missing auth was rejected before model I/O. Replay
   and stale launch were refused. Safe test-only header markers did not cross the
   model boundary, and the response matched the originally prepared attempt.
2. Joined to G5 in an isolated PostgreSQL environment: ordinary management registration
   issued the Worker credential, the stock reverse WebSocket delivered the request to
   the stock Worker model-instance proxy, and CPU Qwen used 22 prompt + 3 completion
   tokens. Exactly one native audit detail committed; four replays did not duplicate.
   Normal usage-reader cookies enforced consumer scope and retained history after
   revocation. Old Worker WebSocket generation was rejected after replacement.
3. A separate CPU runtime trial observed a real restart with the same Docker container
   identifier. Immutable start evidence distinguished the old launch. Stopped
   workloads and mismatched assignments were rejected.

The single-hop and joined verifiers use test-controlled placement, capability enrollment
and local engine lifecycle providers. They do not demonstrate stock scheduler launch,
standard remote preparation, or a production public inference rollout. G4's WAL
verification is separate. No GPU, existing deployment, or production storage was used.

Evidence hashes (SHA-256):
- Worker HTTP: a68b9fb7507296a6e611f6996bfaed03b880e382496ef02bb6d7dc7eed0829d7
- Joined Worker reverse tunnel and PostgreSQL: 2044e0be88e47d663e8117e42d2fca792e75f18ede22f6cb152cacdf18ab6b3d
