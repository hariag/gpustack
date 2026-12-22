# BW150 → RTX 6000D — role material receipt (review only)

This is the **vLLM 0.33 NIXL / UCX TCP CPU-buffer compatibility path**, not the
official DLRouter/DLInfer/DLSlime full stack, RDMA, GPUDirect, or a production
deployment authorization. The actual model experiment completed three
BW150-to-6000D transfers of 77 MiB and 704 external prompt tokens each. The
2026-12-22 material receipt rechecked static experimental assets; it did not
rerun model inference or read a currently loaded GPU worker process.

## Material layout

Use separate disposable, read-only input roots for Prefill and Decode.
Copy from the artifacts of the earlier verified lab, preserving filenames and
internal symlinks. The manifest lists the required subset: build tarballs and
scripts in build/, wheels in wheels/, NIXL installation in runtime/, and UCX
installation in ucx/. The manifest is not a complete software bill of materials:
transitive dependencies, model/tokenizer digests and loaded library maps still
need dedicated evidence. Run the verifier on each role directory:

    python hack/deeplink/verify_bw150_materials.py --role prefill --root "$PREFILL_MATERIALS"
    python hack/deeplink/verify_bw150_materials.py --role decode --root "$DECODE_MATERIALS"

Compare with the pinned hashes before and after any assembly. A new
configuration or rebuild that changes bytes requires review and a new true
compatibility measurement. Do not alter pinned files just to make a test pass.

## Registry and deployment gates

- BW150 has a vendor child-image digest recorded locally. Anonymous registry
  manifest read returned 401, so current independent registry verification
  remains pending. Obtain via the normal authorized registry identity; do not
  extract credentials or infer the manifest from the image config ID.
- NVIDIA evidence currently has a local image config ID and local alias only.
  Rebuild or export the exact environment as a separate reviewed OCI artifact
  (base image, wheel, compiler/toolkit and NIXL/UCX overlay). Resolve its genuine
  platform child manifest and match config, role artifact and loaded-library
  observations. Never relabel the local config ID as a registry manifest.
- Both roles used host-staged CPU KV buffers, FP16, block size 16, LBNHC,
  TRITON_ATTN, HMA and native APC off, and explicit fail-on-load policy. UCX
  versions differ (BW 1.23.0, NV 1.24.0); actual cross-host payload use is
  evidence, not a general version-compatibility guarantee.
- Keep the product staged profile fail-closed until authenticated worker
  receipt collection, reviewed role images/overlays, native worker admission,
  scheduler/sidecar lifecycle, and model gateway tests are all present.
  LMCache-composed BW150 and strict three-component DeepLink remain separate
  unverified gates. This receipt does not authorize either.

No host paths, host names, credentials, or private registry login details
are required to use the normalized manifest.
