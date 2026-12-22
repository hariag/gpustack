# Staged role OCI build gate (isolated, offline)

This is a **review recipe and evidence gate**, not a prebuilt image or approval to deploy. Commit `1417419c` contains the default-off Worker owner, actual native CDI plan composition and reviewed vLLM role launcher. Its formal runtime adapter still requires the exact locally admitted staged image config ID, reviewed role program/model/plugin pins, and the native assigned Workload identity. Docker defaults and stock NIXL/LMCache workloads remain untouched.

## Required evidence and current block

Keep three identifiers distinct:

| Evidence | Reviewed input for this experiment |
| --- | --- |
| BW150 raw parent image config | `sha256:b39d661894e077161ddecb3b1adef672154af801696758924321c78999863630`, historical material reference |
| Previously exercised BW150 role overlay config | `sha256:eaef639c7c727e3afcac48323308c1ed8a03f2de056e2bf819e01435215baf72`, a different local derived image; only use after approving it as the selected parent |
| Vendor manifest lineage from the local review | `sha256:105f64ba3609ba3638ec7d45d97c95f6a84fdb2b117baf9ca9ee62f076745b9f`; this recorded value and a copied OCI label are not independent registry attestations |
| Staged role program | `sha256:6c620fd7f0583e115840b59f8cc1438cfe9daeb21d3b75db37c3e44b0d312e6d` |
| New staged config | **Unknown until the actual selected parent is available and the isolated build completes** |

On 227 all 118 unique local cached image records were inspected. Neither approved parent config, nor matching recorded vendor manifest or base label, was found. The Docker filesystem had 8.6 GB free (99% in use), and its only other general local persistent filesystem had about 9.2 GB free. The six previous small trial-evidence directories occupied about 528 KiB; deleting them would not address the gap. Do not import, preload, pull, or rebuild a tens-of-GB runtime under these conditions. A CUDA image is not a substitute for this Hygon HIP/DTK role.

The preferred next placement is an authorized isolated builder where the reviewed parent **already exists and is not in use by a concurrent hardware experiment**. If the builder on 227 is required instead, secure appropriately sized dedicated storage and legal delivery of the exact parent; do not reconfigure the running Docker root or prune existing shared images.

## Plan and verify without pulling

Use a reviewer-selected `PARENT_CONFIG`, `VENDOR_MANIFEST` and `ROLE_PROGRAM_SHA`. First export a minimally scoped local inspect record with the `Id`, platform, `RootFS`, `RepoDigests` and only the reviewed vendor base label; store it privately. This module does not launch Docker or make network calls.

```sh
python worker_role_oci.py --parent-config "$PARENT_CONFIG" \
  --vendor-manifest "$VENDOR_MANIFEST" --role-program-sha256 "$ROLE_PROGRAM_SHA" \
  --role-program worker_model_entry.py --local-inventory "$PRIVATE_LOCAL_INSPECT"
```

A failed gate means stop before doing anything to the Docker daemon. If it passes, confirm the runtime snapshot is attached to the separately managed, offline builder socket and storage—not the shared Docker daemon. In that already-isolated namespace only, bind a unique **local** staging alias to the exact inspected config, and confirm inspecting the alias still returns the same config. Use a build context containing only the Dockerfile and exact role program. Example after independent approval of that namespace and cache:

```sh
docker --host "$ISOLATED_ENGINE" build --pull=false --network=none \
  --build-arg BASE_IMAGE="$REVIEWED_LOCAL_ALIAS" \
  --build-arg BASE_MANIFEST_DIGEST="$VENDOR_MANIFEST" \
  --build-arg APPROVED_PARENT_CONFIG="$PARENT_CONFIG" \
  --build-arg ROLE_PROGRAM_DIGEST="$ROLE_PROGRAM_SHA" \
  --iidfile "$PRIVATE_CANDIDATE_IID" -f "$TINY_CONTEXT/Dockerfile.staged-role" "$TINY_CONTEXT"
```

The recipe uses no RUN steps or other dependencies: it adds metadata and copies the single reviewed role program to `/opt/deeplink/role.py`. Record the resulting immutable local config ID, inspect it privately, and repeat the evidence gate with `--candidate-inspect` and `--candidate-config`. Require the exact parent's rootfs DiffIDs plus one new DiffID and the pinned labels; this is a local layer-lineage check, not a registry artifact or executable integrity proof.

## No-device ABI acceptance for the actual candidate

Use the **candidate config ID** and the normal role interpreter `/usr/local/bin/python3`. In the isolated runtime run `worker_role_abi.py` with `--runtime=runc --network none -e NVIDIA_VISIBLE_DEVICES=void` (use an explicitly approved plain OCI runtime for the probe), no GPU/RDMA/CDI devices, a least-privilege reviewed UID/GID, dropped capabilities, no daemon socket mounted, and a read-only evidence/plugin bundle. Only approved vendor user-space library files may be mounted if required by that image; no host device access. Pass `--plugin-dir`, `--plugin-pins` (use the supplied `staged-plugin-pins.json` for the exact four files at `8e883167`), and `--role-program-sha256`. The probe hashes actual role.py and connector bytes, rejects visible GPU/RDMA device nodes, checks vLLM0.33.0 and the reviewed HIP ABI, and uses the genuine vLLM V1 factory to resolve both pinned connectors without instantiating one or initializing GPU state. A missing toolkit or ABI is a blocker, not permission to switch to a different image.

The actual candidate no-device ABI gate, normal Worker managed vLLM execution, real DLSlime data and external token counters via the reviewed artifact, and the GPUStack gateway remain separate milestones. The 227 official CDI create-option mapper evidence validates structurally selected device IDs only, not physical access or kernel binding in a built candidate.

## Rechecked evidence

- Current native GPUStack PR #19 head was read back as `7c4344477db9d365c1bb9a79b590a88ad1328623`. Its existing assigned Worker prepare/start check, single physical CDI WorkloadPlan, and immutable role-program preflight remain unchanged by this independent branch.
- 6/6 offline gate tests passed. The live local inventory gate rejected both reviewed unavailable parent IDs; it did not request a build. Unit/negative-inventory log digest `240cef9609a920d134e7803263dd038306af9ac93d2a775c0c9f187364918798`.
- A daemon default runtime can expose devices even with no explicit GPU flag; an initial CPU negative control was promptly refused at the no-device gate. A one-shot explicitly isolated runc container had no GPU/RDMA nodes and correctly rejected its mismatched CPU fixture image because vLLM was absent (exit 2, log `fcdb6f5a44baa054bc21acf015f7998099797421aa3d138f81292b5dfd2020ee`). Passing the no-device guard alone is not an ABI pass.
- The earlier 5/5 normal WorkloadPlan/CPU lifecycle fixture was rerun in explicit runc with the hard no-device assertion before the tests. It passed 5/5 in 11.63 s; result log SHA-256 `45a222239e184a5c4d7f2e00bde3007a0b3185574628fcb6c471de87c15f8e67`. No role image was built.
