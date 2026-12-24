# BW150 CDI role identity gate (local candidate)

The numeric OCI user must resolve through NSS before importing Torch on the
strict CDI path. A non-root container with no passwd entry for its effective
UID can fail DTK initialization even when the selected device nodes and
read/write permissions are correct.

Use the isolated candidate builder only with an already reviewed local image
alias, and verify its config digest against the approved parent first.

```sh
docker image inspect "$REVIEWED_LOCAL_ALIAS" --format '{{.Id}}'
docker build --pull=false --network=none \
  --build-arg BASE_IMAGE="$REVIEWED_LOCAL_ALIAS" \
  -f hack/deeplink/Dockerfile.bw150-nss -t bw150-nss-local:review .
```

The builder intentionally rejects a parent with an existing UID or GID 1000.
Inspect and review that parent's user/group configuration instead of
overwriting another identity. The child config digest is new: it requires
fresh role artifact review and a separately verified registry manifest before
publication. Do not use a local config ID as a registry digest.

The workload must still run as non-root with no added capabilities,
no-new-privileges, and exactly its designated physical device. The preflight
does not change user, permissions, device visibility, security profile,
admission, or fallback behavior. It raises an actionable error before Torch
if the role identity is absent.

A hardware experiment isolated the failure on BW150 with DTK 26.10:
without an NSS passwd identity, HSA returned 0x1008 and HIP returned 101;
adding only the missing passwd identity preserved the same non-root
device/security constraints and returned 0 for both initializers.
Independent single-card Torch tensor probes on each of two devices computed
the expected result. A separately built local child completed Qwen3-0.6B
offline inference and exited successfully. These are bounded component
observations, not GPUStack scheduler, complete P/D, DLInfer, or product
release acceptance.

A separate private Docker/CDI trial found an independent failure mode: a
daemon started with umask 077 produced an inaccessible container DRM parent
directory. Reusing the same isolated image store and CDI spec with daemon
umask 022 yielded root-owned /dev/dri mode 0755 and the intended individual
device nodes at 0660. Each physical UUID independently passed a real tensor
probe as UID 1000 with CapEff=0, NoNewPrivs=1 and Seccomp=2. The global Docker
daemon and its CDI configuration were not changed. The directory preflight
fails closed; do not use chmod on host devices or a privileged role as a
workaround.

A follow-up used a fresh private daemon run with the same isolated CDI spec,
verified local child config and umask 022. Two independent non-root vLLM
HTTP services were started simultaneously, one per physical UUID. Each
exposed only its own card/render nodes; both health and completion requests
returned HTTP 200. A deterministic five-input-token prompt produced eight
completion tokens and identical output on each service. Containers and
private engine were removed/stopped, and both devices returned idle. This
is independent CDI HTTP inference, not KV transfer/P-D or full Worker
acceptance.

The next isolated trial retained the previously pinned role program, model
tree and four connector files. The corrected local staged artifact passed
physical UUID/BDF and role/model SHA256 preflight on both Prefill and
Decode; both ready endpoints returned HTTP 200. A separate direct lab
harness used the pinned DLSlime 0.1.22 loopback TCP sidecars to transfer
5,505,024 actual KV bytes for 48 of 49 input tokens between the two
non-root BW150 roles. Both sidecar receipts and actual source/sink payload
hashes matched. Decode returned HTTP 200 with the same output as the
standalone baseline and counter deltas of 48 external, 1 local compute,
0 local cache hit. A deliberately missing/invalid staged payload returned
HTTP 500 without increasing those counters; standalone recovery returned
HTTP 200. Both GPUs returned idle after cleanup.

This is E2 direct staged model P/D plus host-memory TCP transfer, not
GPU-direct and not formal Worker or DLRouter admission acceptance. The
staged artifact has a new local config digest and requires fresh review
before a Server/Worker launch. Continue to keep the public profile
default-off.

Run the no-GPU regression test:

```sh
python -m unittest discover -s hack/deeplink -p test_bw150_nss_preflight.py -v
```

Keep the staged profile default-off until the current reviewed artifact,
actual Worker launches, role bindings, transfer/output, failure with no
recompute, and resource cleanup are independently proven.
