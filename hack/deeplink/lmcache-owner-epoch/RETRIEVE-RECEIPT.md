# Experimental structured LMCache retrieve receipt

This is an external connector for the isolated experiment, not an LMCache or
vLLM fork/patch and not a new API. The prior restart experiment is untouched.
The default LeaseProbeConnector does not produce these receipts.

## Observation point

Pin the original vLLM 0.33.0 and LMCache 0.5.8 release
([LMCache exact source](https://github.com/LMCache/LMCache/tree/651617efcd556edf27387b646997869a2805fad2)).
The named lab connector lets the Worker submit through
`LMCacheMPWorkerAdapter.submit_retrieve_request`. When that creates a genuine
`DeviceMessagingFuture`, it wraps it without changing native submission,
polling or recovery. Native `_poll_transfer` still calls `query/result`; the
result first consumes the original server response and device IPC completion
event. The receipt requires exactly `True` and an actual IPC event, not a
finished-request marker, cache log or estimated counter. False, an exception,
a dropped retrieve, no device event, an owner epoch change, or any missing
rank is not a hit. Result values from bypass paths or non-device futures do
not generate a receipt. This profile supports only one real KV group,
a prefix of whole cache chunks, no preexisting APC overlap, and one native
retrieve per in-flight request. Tokens count the shared range once, not once
per rank.

## Isolated driver assembly

- The private supervisor starts an exclusive mode-0700 directory, binds only
  to loopback, uses a fresh registered attempt (32 lowercase hex), and never
  reuses a directory or attempt for a run. Workers, the controlled application
  and the supervisor share this directory in the same private container;
  no untrusted client can touch its files or directly reach vLLM.
- Use `receipt_entry.py serve` on each experiment Prefill, register
  `LeaseReceiptConnector` via its module path `dot_receipt_connector`, and
  set `DOT_RETRIEVE_RECEIPT_DIRECTORY` to that private directory. Keep the
  existing LMCache daemon epoch patch and regular NIXL CPU-buffer transfer.
  The decoder connector remains unchanged.
- For the original fixed lab tags, open one ordinary request on each
  Prefill and wait for the existing positive pin observation. After choosing a
  worker, verify its current owner generation and pin count. Wait for loser
  cancellation. Atomically write `<tag>.<owner>.claim.json` using exactly
  Claim's fields: owner, epoch, attempt, native_id, reservation_id, tokens,
  ranks (vLLM TP x PP). Then release the existing gate with the same epoch,
  and await that same HTTP response. Claim metadata is only loaded from the
  private directory by the trusted scheduler, not accepted from the request.
- Call `aggregate` with the original private Claim. Every exact rank
  receipt must independently match the full native request metadata.
  Check current owner epoch again before use because an aggregate from an
  old epoch must not be released to the router. Verify the Prefill response
  `remote_request_id` matches the admitted native ID. Feed the flattened
  owner+epoch fields into the trusted DLRouter driver's RetrieveReceipt.
  Then use the existing Decode path and confirm independent external-token
  and byte deltas and equality to a control response.
- There is no bundled live router driver yet. This branch adds the Worker
  evidence hook and documents how to join it to the independent DLRouter
  provider; it does not claim real 2P1D. No official LMCache source changed.
  The source uses documented connector registration but deliberately pins
  LMCache's internal adapter/future contracts to the above version.

Run compatibility fixtures from this directory:
`python -m pytest -q -c /dev/null --confcutdir . test_retrieve_receipt.py`.
These are upstream-API-shape future fixtures, not CUDA, real sharded
retrieve or native app evidence.
