# C500 → BW150 role-plan review (disabled)

This inspection-only recipe represents **vLLM 0.33 / NIXL 1.5 / protocol 15**
with FP16, TP1, TRITON_ATTN, LBNHC, block 16, HMA off and UCX/TCP host staging.
It is not GPU-direct. It is not deployed by GPUStack; the validation function
returns a correlation ID, never an allowlist entry or activation grant.

| Mode | Prefill | Decode | Existing evidence |
| --- | --- | --- | --- |
| pd | no extra cache policy | consume NIXL handoff | physical C500 → BW150 |
| gpu-kv-aware | native GPU KV events | consume NIXL handoff | separate clean-generation 2P1D A/B |
| prefill-lmcache-cpu | LMCache MP CPU tier; native APC disabled | consume NIXL handoff | separate routed 1P1D only |

Do not treat an LMCache CPU hit as physical GPU residency. The last mode does not
select a Prefill based on CPU residency. Do not enable both modes in one plan.
A failed NIXL handoff is not an LMCache lookup miss and must not trigger Decode
recomputation. Wrong direction or engine type is outside this recipe.

Populate exact model/tokenizer digests and per-role OCI child-manifest, effective
build and loaded transport digests only from a separately verified release
manifest. The repository intentionally supplies no admitted release pins. A
trusted collector must independently measure the same properties, resolve current
worker generations, and bind observations and requests to the server-derived
tenant/deployment/salt scope; this offline function does not establish those
trust boundaries. Vendor differences are scoped to the roles, not folded into
the shared wire ABI. No private host details or unverified release digests belong
in this file.

Run offline:
`PYTHONPATH=hack/deeplink python -m unittest discover -s hack/deeplink -p test_v033_role_plan.py`.

Before enabling anything: verify the locked platform artifacts, real native
GPUStack role reconciliation and restart, fresh and stale events, isolated salt
controls, exact receiver-byte accounting and failed-handoff behavior at the
gateway. Then run the paired frontend and diagnostics acceptance. This does not
clear strict DLInfer/DLSlime, GPU-direct, or cross-vendor restart issues.
