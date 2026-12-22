# Exact BW150 relocated staged candidate: real no-device ABI witness

The prior staged OCI `0026005d…` is **retired**. In that image, the staged connector path under `/gpustack` was unreachable for UID 1000: the root-owned ancestor was mode 0700. The actual PermissionError trace (errno 13 from `Path.is_dir()`) has SHA-256 `7c7d2da5a6792613a788dd918d636174767d4c5fd9b788125767b7c5c5bf12e2`. The correction in `d2104b9` uses the already traversable `/opt/deeplink/staged-*` paths for only the private staged-role program, config, connections and files. No inherited directory or host permission was relaxed. The original plain-runc WorkloadPlan/permission recheck passed 6/6 and its log SHA-256 is `96dddf50b643e7bb405e1799e40efe857036c2a41efb7ccb97e3e501237838fe`.

## Built and actually verified on BW150

- Reviewed existing local parent config: `sha256:eaef639c7c727e3afcac48323308c1ed8a03f2de056e2bf819e01435215baf72`, vendor lineage evidence `sha256:105f64ba3609ba3638ec7d45d97c95f6a84fdb2b117baf9ca9ee62f076745b9f`.
- Exact new local config: `sha256:995e35fa45cec0a42d873d2e48acab1ef98eff4c03a67045a9813b4830f7fe77`. Actual lineage: 41 parent DiffIDs plus one COPY DiffID, `sha256:9be31e91006e6d4332424f89515f461345418f6ef914b256b60678a4e55b0e1d`. Candidate evidence JSON SHA-256 `aa8481810a9a50815a73cb9055451ef1bdc0847f14e51d21a88cb22bc9a307dc`. No fresh pull or large parent import for this build.
- Actual same-child readback: UID 1000, no GPU/RDMA nodes, staged-only `PYTHONPATH=/opt/deeplink/staged-plugin`; actual role program SHA-256 `f8e32b2e989ec663481eab5d0b1bd80a5b918eb9714d9751232f9fd967a71a34`. Actual distribution `0.33.0+dtk2610.torch2130.2612042108.g6d95a5`, exact METADATA SHA-256 `c46b3b3d8fa2e0d59f3678c7488cf462dd7f72631adc08bc3c443db0a91883b4`; effective module path and the pinned version/official V1/core source files matched. The actual parent evidence was used as a reference, not as a child result.
- The second actual same-child stage **exited zero** after real vLLM V1 factory resolution of `DLSlimePrefillStage` and `DLSlimeDecodeStage`. Active module version `0.33.0`, HIP `7.2.26365`; no model was initialized and GPU state remained uninitialized. Both JSON records are from the same isolated plain-runc `--network none`, non-root/read-only child run. Result-log SHA-256 `c8fb27cf560ad0d88067921f2d37a8431f15dec72537ab6354568c21ae137a47`. The default Docker daemon configuration was not modified and the probe container was removed.

## Rerun without widening the gate

On the same approved isolated builder/runtime with the existing verified layers, independently inspect the actual local candidate config and pass that exact ID to `run-relocated-abi.sh`. Do not start from the retired image or pass an arbitrary tag. Use plain runc, network off, no GPU/RDMA/CDI devices or host daemon socket, `--user 1000:1000 --read-only`, the existing approved role library environment and read-only vendor user-space library mount, private writable tmpfs for `/tmp`/cache. Mount these audit files RO at `/audit` and only the four reviewed files from the pinned `8e883167` connector revision RO at `/opt/deeplink/staged-plugin`. The exact argument is the immutable verified config above.

```text
/bin/bash /audit/run-relocated-abi.sh sha256:995e35fa45cec0a42d873d2e48acab1ef98eff4c03a67045a9813b4830f7fe77
```

The first record reads and checks the real child's files and prints evidence, not acceptance. Only then does the exact-image ABI probe check the actual interpreter, distribution, selected code/metadata, HIP, connector location and real V1 factory together. Default upstream-only distribution comparison remains exact `0.33.0` when no reviewed exception is used. Old `0026005d…`, rebuilt image IDs, fake suffixes, and different package bytes do not qualify. `diagnose_staged_abi.py` preserves exact script and exit behavior while only providing sanitized permission categories if needed.

This result authorizes no production deployment, does not show actual connector construction or Qwen KV movement, and does not pass GPUStack staged P/D, gateway, device allocation, DLInfer, GPUDirect or the full DeepLink hardware matrix. The next separately coordinated verification is two real scheduled staged model roles, same-request dual receipts and actual Decode external-KV token delta.

Local policy and diagnostic controls: 7/7, including refusal of the first child with the new pin. The actually executed ABI script SHA-256 is `967bd6bf35016c2b72934e2b5c2fa210f102b28e2d58b0145af101229f10ae84`.
