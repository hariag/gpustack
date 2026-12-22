# Official vLLM Router v0.1.17 artifact gates

The upstream release publishes the official router OCI image. The expected
linux/amd64 manifest is
`sha256:cee5be1e3befa8784aa38ad1dfdfce5c121a9d067026d441988e25415404ba2e`.
The pinned official GPUStack Runner 0.1.34.post7 catalog records that same
platform manifest under `gpustack/mirrored-vllm-router:v0.1.17`.
Use the normal Docker Hub registry endpoint and only its verified content;
the source wheel/build is not interchangeable with this manifest digest.

`cache-official-vllm-router.py` uses standard crane public OCI blob requests
for exactly the platform manifest, and salvages only complete digest-matched
members from an earlier partial Docker archive. Verified blobs are reusable
between bounded attempts. It does not mount Docker, configure a registry or
transfer anything. `verify-official-vllm-router.py` independently validates
the manifest, config, compressed layer digest and uncompressed rootfs digest
before the Docker archive can be transferred. No GPU is required.

The official Runner wheel locked in GPUStack's package is checked against
the PyPI lock hash before mounting in a scoped no-device validation.
`probe-official-pd-router-catalog.py` probes actual GPUStack's selector:
an explicit AMD64 selection returns the expected official manifest and
Router executable; two eligible platforms without preference are genuinely
ambiguous. This does not establish the Worker capability/platform selection
in a live preview. The old frozen Runner version also contains this
Router entry but is not the version locked in the product wheel.

The official catalog CUDA vLLM 0.33.0 image is not the existing local
Dynamo-derived engine and does not itself record NIXL for that entry.
The measured vLLM 0.33.0 / NIXL 1.5.0 packages from the existing cached
engine are real local evidence, not an official catalog record. Do not
invent a Runner source entry or skip normal approval. Keep GPU disabled
until genuine preview, assignment, physical device and cleanup are complete.
