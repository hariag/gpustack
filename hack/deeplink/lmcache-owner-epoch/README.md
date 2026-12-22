# DeepLink CPU LMCache owner-restart lab

This optional lab is not imported by GPUStack, changes neither defaults nor
public routing, and is not a production deployment recipe. It runs two
Prefill engines and a Decode engine in one offline container on three A10s.
It used Qwen3-0.6B, vLLM 0.33.0, LMCache 0.5.8 and the NIXL/UCX CPU-buffer
transfer route, not strict DLInfer/DLSlime or GPU-direct.

## Reproduce the post-allocation restart test

Supply a local compatible vLLM/NIXL image, an extracted pristine matching
LMCache wheel (including extensions), and a local Qwen3-0.6B model. Install
nothing into host services. Use three idle GPUs and an exclusive directory.

    bash reproduce.sh /absolute/wheel-unpack /absolute/Qwen3-0.6B \
      sha256:26a0b9eeec3868f7084e94a4075483340046a311f246868405bbe4882876bdff \
      0,1,2

The harness installs an instrumented connector and the isolated daemon
patch. A request acquires a real LMCache read lock via the native lookup.
The prefill scheduler is paused after admission; the supervisor replaces
the cache owner with a new generation, then lets the GPU worker issue the
old retrieve. Success requires an explicit daemon-side epoch mismatch for
the same native ID, HTTP 500, and no Decode effect for the stale request.
An unchanged owner must still read 512 CPU-cached tokens with the same
request ID, hand off via NIXL, and match baseline Decode tokens.

### Verified 227 result

- Post-allocation request cmpl-a908e9d69c5c0135-0-9188bdd6 was rejected by
  the new daemon at RETRIEVE, before CUDA IPC and store access.
- Retry via unchanged owner cmpl-bc95b81ce05a9938-0-8f09147d (a different
  request and already-pinned peer) received two local L1 chunks, actually
  retrieved 512 tokens and transferred 84,410,368 bytes. Decode
  cmpl-be8a6249b21fc088 consumed 730 external-KV prompt tokens with
  zero failed transfers and exact token output match.
- Log SHA256s: smoke 1bd9ace50d108473b28e66110c607a8a4088e28377a153033b37acb712d80b5a;
  restarted daemon 25ab1de243ec8a7bb993127bd605d0d0414936296cefc1ea2c5b49b857c8a32d;
  survivor daemon 86e8282b907a0bd9564424e02ed0c1095ac596c76e54a6620dba0af50444d092.
- Exit 0, isolated container removed, all GPUs restored to idle.

### Scope and production gate

The file barrier is test-only. Epoch metadata on the request is injected by
the probe in the scheduler, not accepted from a public API. The compatibility
guard permits untagged requests for fixture warmup; it must not be relied on
for untrusted callers. A production integration must mint metadata from
authenticated membership, require it for the guarded profile, defend against
duplicates before job registration, coordinate cancellation/session cleanup,
and preserve the existing standard non-LMCache path. Coordinator hints and
ordinary health pings are not owner receipts. No product gateway integration,
performance conclusion, or broad concurrency claim is made by the restart test.
