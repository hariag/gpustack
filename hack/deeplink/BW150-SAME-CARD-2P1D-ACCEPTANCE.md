# BW150 same-card 2P1D acceptance

This is an isolated functional check, not a GPUStack product admission change. It exercises vLLM 0.33.0 with Qwen3-0.6B FP16 and the staged DLSlime 0.1.22 loopback TCP path. The test driver selects the producer explicitly; this does not test DLRouter's producer-selection policy.

## Placement and result

| Role | Placement | Result |
| --- | --- | --- |
| P0 and P1 | Two independent non-root vLLM instances on the same BW150 | Both healthy; 27,479 of 65,520 MiB in use at the measured ready-state sample |
| Decode | A second BW150 | Four requests consumed real KV exported by the selected producer |

Two waves sent overlapping HTTP requests to the producers. Each producer exported a 48-token and a 64-token prefix across the two waves. Decoding matched the independent baseline for all four requests. The decode token-source counter deltas were 224 external tokens, four locally computed tail tokens, and zero local-cache-hit tokens. A deliberately invalid attempt returned HTTP 500 without advancing the decode counters, followed by a successful standalone recovery request. The isolated engine exited normally with no test containers remaining; both cards were idle.

## Reproduction boundary

Start three private, non-root services with distinct staging directories and identical model and KV protocol identity. Bind only the reviewed physical device to each service; for this lab the P instances each used a GPU memory-utilization setting of 0.20. Keep the driver and both DLSlime TCP peers in a private loopback-only namespace; do not expose their endpoints. Establish full-prompt decode baselines, then submit two producer requests together, validate the distinct offers and transfer receipts, pass each offer to Decode, and compare its output and metrics against the baselines. Repeat with the other prompt length on each producer. Fail closed on a corrupted offer and verify recovery and resource cleanup.

The transfer is host-staged TCP, not direct HBM transfer. Overlapping HTTP request windows do not demonstrate overlapping GPU kernels, throughput gains, cross-node operation, native DLInfer, or support for physical-card oversubscription in the public Worker.
