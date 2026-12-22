# vLLM 0.33 / DLSlime host-staged RoCE model KV lab

This is an **opt-in experiment**, not GPUStack's deployed backend or an official
vLLM/DLInfer/DLEngine integration. It demonstrates real Qwen3-0.6B FP16 KV
transfer across RTX 6000D and Hygon BW150, using a V1 out-of-tree connector and
unprivileged, one-shot DLSlime sidecars. Accelerator memory is copied through
host buffers: **not GPU-direct RDMA**. No automatic router, LMCache, multi-rank,
production admission or recovery claim is made.

## Verified hardware runs

| Prefill → Decode | Prompt → externally computed KV tokens | KV payload | Decode / wrong digest / standalone |
|---|---:|---:|---|
| RTX 6000D → BW150 | 49 → 48 | 5,505,024 B | 200 / 500 / 200 |
| BW150 → RTX 6000D | 65 → 64 | 7,340,032 B | 200 / 500 / 200 |

Both models used vLLM 0.33.0 and the same Qwen3-0.6B weights, tokenizer and
configuration bytes. Both actual workers registered 28 layers, FP16,
16 tokens/block, 8 KV heads, head size 128, explicit Triton HND packed K/V,
strides [32768,256,2048,1]. The vendor runtimes were CUDA on NVIDIA and DTK/HIP
on BW150; they are not interchangeable images. The only material difference
in registered shapes was slot count. Each positive Decode generated two
tokens and matched standalone output exactly. Actual
`vllm:prompt_tokens_by_source_total{source="external_kv_transfer"}` was
48 and 64, respectively; `local_cache_hit` was 0. One tail token was
intentionally computed locally on each positive run. Do not count the
cumulative `external_prefix_cache_hits_total` as consumed KV: it can also
count transfer candidates and failed attempts.

Forward payload SHA-256:
`acc5ee1779057e5c0ad0fee91e6ef27041f6c62dd4983e549b2feec0c36c0acf`.
Reverse payload SHA-256:
`14f497486de73c9591f10f295fbe0213949068547ec0ecf535f7c93b51c1d4e5`.
Both sides verified exact bytes. The original forward run used timed
submission; **that alone is not a production readiness proof**. A later
minimal 49-token forward rerun used the same connection/attempt-bound receive
arm as the 65-token reverse run and again measured 48 external tokens,
zero local cache hits and two matching completion tokens. In both arm
runs a stale pair was refused; a deliberately delayed receiver left the
source unsent. The sender only sent after a fresh receive was submitted.
Posting via the native API does not independently prove CQ completion; these
tests required both native successful completions and exact SHA-256.

| Arm run | Source send-to-completion | Receiver submit-to-completion |
|---|---:|---:|
| RTX 6000D → BW150 | 9.744 ms | 817.210 ms |
| BW150 → RTX 6000D | 3.373 ms | 838.829 ms |

These are individual monotonic samples from distinct endpoints. The receiver
measurement includes the authenticated control handoff; neither column is a
bandwidth or end-to-end inference latency benchmark. A clean checkout of the
initial public experiment commit separately passed all 12 CPU unit tests using
the lab's PyTorch runtime without network or accelerator exposure.

## Prepare

1. Use isolated nodes/containers and dedicated empty staging directories. The
   example expects one GPU, TP/PP/DP=1, one dense attention group, no prefix
   caching, eager mode, matching model bytes and tokenization on both workers.
   Do not attach it to a shared, public model port. Use the native V1 model
   runner mode tested here (`VLLM_USE_V2_MODEL_RUNNER=0`). On the offline
   NVIDIA trial `VLLM_USE_FLASHINFER_SAMPLER=0` avoided the unrelated sampler
   JIT dependency. vLLM and PyTorch are assumed to already work on each GPU.
2. Compute a shared identity from the exact three inputs, from within each
   model directory:
   `sha256sum config.json tokenizer.json model.safetensors | sha256sum`.
   Pass the leftmost digest to both connectors. Other checkpoints may need
   additional manifest entries. The model/layout fingerprint is an explicit
   admission gate, not permission to reinterpret arbitrary cache formats.
3. Establish native RoCE on both hosts and check active NIC/GID first.
   On Broadcom, the compatible build used
   [hariag/DLSlime v0.1.22 compatibility patch](https://github.com/hariag/DLSlime/commit/427f0005ddf4ce4ba61e874d28b0596c537d6493),
   with scoped `SLIME_META_INLINE_BYTES=0` and `IBV_DRIVERS=bnxt_re` on
   that host. The peer used the stock 0.1.22 wheel. Set each host's actual
   `SLIME_GID_INDEX`. Do not change system NIC, Docker or switch configuration
   to meet this experiment. Use a Python version matching each native wheel;
   sidecars can use a different Python ABI than vLLM.
4. Set each worker's `PYTHONPATH` to this checkout's `plugin/` directory.
   Run V1 worker flags (arguments below are common; supply each node's local
   model, chosen GPU and isolated namespace):

   ```text
   python -m vllm.entrypoints.openai.api_server --model <MODEL_DIR> \
     --host 127.0.0.1 --port 39219 --served-model-name qwen-kv-layout \
     --dtype float16 --block-size 16 --max-model-len 256 \
     --max-num-batched-tokens 256 --max-num-seqs 1 --enforce-eager \
     --disable-hybrid-kv-cache-manager --no-enable-prefix-caching \
     --attention-backend TRITON_ATTN --kv-transfer-config '<ROLE_JSON>'
   ```

   Producer role JSON:

   ```json
   {"kv_connector":"DLSlimePrefillStage","kv_connector_module_path":"kv_p_stage","kv_role":"kv_producer","kv_load_failure_policy":"fail","kv_connector_extra_config":{"allow_isolated_stage":true,"stage_dir":"<PRIVATE_PRODUCER_STAGE>","model_fingerprint":"<MODEL_SHA256>","generation":"<REQUEST_SOURCE_GENERATION>"}}
   ```

   Decoder uses the same format with `DLSlimeDecodeStage`, `kv_d_stage`,
   `kv_consumer` and its own `stage_dir`. Its configured generation matches
   the source worker generation. The source stage must be writable by the
   producer; the decoder stage must be readable (prefer a read-only mount in
   the worker) and writable only by the authorized local receiving sidecar.
   For a group-read-only destination, explicitly map SID/GID and use a
   restrictive setgid directory. Do not grant broad permissions.

## Run one attempt

1. Start one `lab/model_transfer_bound.py source <RDMA_DEVICE> <WORK_DIR> <PRODUCER_STAGE>` code process and one
   `lab/model_transfer_bound.py sink <RDMA_DEVICE> <WORK_DIR> <DECODE_STAGE>`
   code process using each host's native DLSlime Python. Use a hard timeout
   (for example 175 seconds) and fresh private work directories outside the
   model mounts. Do not reuse connection files. Over an existing authenticated
   channel, copy each `qp.json` only to the other process's `peer.json` and
   wait for both `ready.json` files, cross-checking the pair ID. QP
   descriptions contain transient MR registration information: keep them out
   of logs, repos and user-visible artifacts.
2. Invoke `lab/probe_model.py prefill --tokens 65 --attempt <FRESH_32_HEX> --out <PRIVATE_RESPONSE_JSON>`
   from the producer's private network namespace. Immediately generate small
   control JSON with `lab/build_control.py --source-ready <FILE> --sink-ready <FILE> --prefill-response <FILE> --out <NEW_CONTROL_DIR>`.
   The helper writes only metadata; actual KV must not traverse the control
   channel. Move `go.json` atomically to both sidecars, and
   `stale-arm.json` to source. Move `permit-recv.json` to sink only once
   armed from the controller; for the delayed-receiver negative control,
   first check the source reports `STALE_ARM_REFUSED` but has no send
   receipt. Deliver the sink's `sink-arm.json` to the source only after
   `SINK_RECV_SUBMITTED`. The sender validates a matching attempt, paired
   descriptor hash, payload digest and byte count before sending.
3. Require both zero exits, successful native completion and receipts with
   same attempt, pair, byte count and SHA. The receiving sidecar deposits the
   packet atomically in its local private stage. Before the short lab offer
   expires, invoke `lab/probe_model.py decode --tokens 65 --decode-control <DECODE_JSON>`
   from the private decoder namespace. Verify the worker logs
   `DLSLIME_REAL_DECODE_LOAD` and the actual
   `vllm:prompt_tokens_by_source_total{source="external_kv_transfer"}` delta
   is 64 (or 48 for 49-token input). Require matching standalone text and two
   completion tokens. Run the bad-digest negative before expiry; it must
   respond HTTP500 while standalone still returns HTTP200. A 200 with no actual
   external-token delta does not pass.
4. Stop only the processes/containers started for the trial. Verify RDMA QP
   release and accelerator memory returned. Remove local staged KV files and
   transient QP/peer credentials. Preserve only sanitized metadata, metrics
   and hashes for reproducibility.

In this isolated lab the cross-host controller is an authenticated operating
channel; this is not a secure general-purpose network daemon or authorization
flow. The test client uses synthetic token IDs. Model workers are not to be
exposed directly. Real admission must enforce tenants, model/route permissions,
nonce lifetime, cancellation, hard resource budgets and actual transport
receipts. The standalone `kv_lease.py` reference and unit tests cover
single-claim/cancel/replay behavior; it is not wired into a deployed admission
or sidecar service. This branch does not include original model caches, raw
logs, endpoint addresses, credentials or install scripts.

Run isolated CPU tests with an environment containing PyTorch:
`PYTHONPATH=plugin python -m unittest discover -s tests -v`.
