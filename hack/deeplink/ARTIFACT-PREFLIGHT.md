# Offline DeepLink artifact byte preflight

This tool verifies only the bytes you provide against the existing experiment's
published pins; it does not download inputs, build or publish an image, run
vLLM, change a worker, derive a registry manifest from an image config ID, or
grant GPUStack admission. Run it in scratch on verified exports, not by
mounting over live engine files.

## NVIDIA UCX

From the exact [release inputs and patch documented here](UCX-REPRO.md), run:

```bash
python3 hack/deeplink/review_runtime_artifacts.py ucx \
  --source ./ucx-1.23.0.tar.gz \
  --release ./ucx-1.23.0-ubuntu24.04-mofed5-cuda13-x86_64.tar.bz2
```

This checks the official source and runtime archives and the checked-in patch.
The JSON stage is `inputs_only`; it says nothing about the corrected UCS
binary. If you have the **actual exported** corrected UCS binary from the
hardware run, add `--libucs ./libucs.so.0.0.0` to also require its exact
recorded SHA-256. That returns `inputs_and_lab_libucs`. A local rebuild with a
different toolchain may differ; do not substitute its hash, bless a different
library, or claim it was mapped by the tested process. Match the exact bytes or
repeat native acceptance with the rebuilt artifact and collect new evidence.

The script verifies the supplied archive as bytes, not the contents of a
runtime mount or an OCI image. It does not verify effective UCP/UCT/UCM loading,
worker identity, or the runtime network environment. Independently verify
the NVIDIA child manifest, an immutable managed overlay/derived image and
effectively mapped components before considering an integrated deployment.

As a separate CPU structural check on the verified source archive, a
`patch --batch --dry-run --forward --fuzz=0 -p1` in isolated extracted source
must accept the checked-in patch; a successful dry run is not a binary build.

## C500 LMCache layout helper

Use the regular, unmodified `lmcache/integration/vllm/utils.py` file exported
from the known lab vendor runtime. Generate the staged file in scratch, then
independently verify it:

```bash
python3 hack/deeplink/stage_c500_lmcache_layout.py ./vendor-utils.py ./staged-utils.py
python3 hack/deeplink/review_runtime_artifacts.py c500-lmcache \
  --original ./vendor-utils.py --overlay ./staged-utils.py
```

The verifier pins both files using the checked-in helper's SHA-256 literals
and replays the transformation in memory. It parses the generated Python
without importing vLLM/LMCache or executing its contents. A positive
`replayed_overlay` receipt says the overlay can be derived from those exact
vendor bytes, not that the worker loaded it or that a C500 registry image
manifest exists. Acquire and verify the C500 **registry child manifest**
separately. The observed C500 image config ID must never be used as a
registry manifest digest.

All successful receipts are deterministic JSON without local file paths and
explicitly say `offline_file_bytes_only`; mismatches exit 2 with no receipt.
`python3 -m unittest discover -s hack/deeplink -p test_runtime_artifact_preflight.py`
runs without Docker, GPU access, registry access, vendor archives, or GPU
libraries. The checked-in patch pin is tested with actual bytes; other
success-path archive/vendor unit fixtures are deliberately synthetic.
