# Hygon BW150: native role preparation review and DTK support question

## Request for Hygon support (draft, not sent)

Does DTK 26.10 support **one BW150 mapped by CDI to a non-root Docker process** with the four specified device nodes, normal seccomp, no added capabilities, and these user-mode driver build IDs? What is the supported minimal device and host-driver/user-space combination? In particular, which node should be used when read/write open on the selected DRM primary node returns `ENODEV` while its matching render node, `kfd`, and `mkfd` open normally?

| Field | Sanitized reproduction |
|---|---|
| Hardware / identity | BW150, PCI vendor/device `1d94:6320`; one selected DCU; other GPU not exposed |
| Runtime | DTK 26.10, PyTorch 2.13.0/HIP 7.2.26365, Docker 29.1.3 API 1.52, runc 1.3.4; model not mounted for diagnosis |
| Isolation | UID/GID 1000, supplementary video and render groups applied; CapEff=0, NoNewPrivs=1, standard filtered seccomp, private network; exact single-device CDI configuration |
| Access | `/dev/dri` mode 0755, searchable; selected `cardN`, matching `renderDN`, `kfd`, and `mkfd` pass discretionary R/W checks. Actual `open` of the selected card returned 19 (ENODEV); the other three returned 0. |
| ABI | Mapped `libhsa-runtime64.so.1.11.0` Build ID `0a9a95e0f49c2cb1e6458d94152605449d9cdf43`, `libhydrm.so.2.4` `e83323a165882c47300ca135fc7ab5066e473417`, `librocprofiler-register.so.0.6.0` `c50c570318a5c15a1040183290e3c7234d645866`; HIP resolves to `libgalaxyhip.so.5.2.26365.2328-0599bcb4` (no GNU Build ID reported). |
| API results | Independent processes: `hsa_init()` → `0x1008`; `hipInit(0)` → `101`. PyTorch's enumeration reported one, but properties initialization returned “No CUDA GPUs are available”; no tensor or model ran. |

The [official Hygon DTK page](https://developer.sourcefind.cn/dtk) announces BW support in DTK 26.10; the public [deployment resources](https://developer.sourcefind.cn/tool) do not document this exact least-privilege CDI case, the observed `ENODEV`, or Hygon-specific semantics for these code values. For reference only, [upstream ROCr](https://github.com/ROCm/ROCR-Runtime/blob/master/src/inc/hsa.h#L157-L162) names `0x1008` `HSA_STATUS_ERROR_OUT_OF_RESOURCES` (not proof of exhausted VRAM), and [upstream HIP](https://rocmdocs.amd.com/projects/HIP/en/develop/reference/error_codes.html) names error 101 `hipErrorInvalidDevice`. This does not identify the Hygon driver cause. An `ENODEV` from the primary node also does not by itself prove it is the cause of HSA failure.

**What has been ruled out as a sufficient explanation:** incorrect GPUStack preparation ordering; missing role-container creation; missing CDI selection; an inaccessible `/dev/dri` parent; missing video/render group alone; mere enumeration; the `hylog` warning (also present on the successful native comparison). The staged image adds only the role entry script to the same DTK/Torch/HIP parent, not a second runtime. The recorded successful native NIXL comparison used the same CDI specification; it did not archive the effective user and security options, so it does not prove this non-root staged combination is supported.

**Only next validation condition:** obtain the vendor-supported minimal non-root configuration or a deterministic driver/runtime cause. Review the exact confirmed configuration first, then require a single selected UUID/PCI to pass real non-root HSA/HIP initialization and a minimal tensor before any model or dual-role test. Do not add privileges, widen device exposure, change host groups, or update host drivers as a workaround.

## GPUStack lifecycle repair

Reviewed native instances with no workload during `INITIALIZING` / `DOWNLOADING`, or an in-flight `STARTING`, are legitimate. The reconciler now waits only in these existing native phases and only within the bounded preparation window. It re-reads the exact assignment before reporting timeout and leaves the ordinary backend and missing RUNNING engine failure handling unchanged. This change does **not** enable the experimental profile or correct the Hygon initialization issue.

Evidence from the isolated staged combination: real serialized DTO A/B old 6 failures vs new 9 passes; 5,797 Worker/registration/role regression tests passed (11 skips); registered Worker + real PostgreSQL A/B reproduced false ERROR with the old reconciler and preserved both live phases with the new one. Standard Scheduler then allocated the two real GPUs and created both non-privileged role containers; both stopped before HSA/HIP initialization completed. No staged inference, KV transfer or fault-control pass is claimed.

Integrity references (sanitized, not raw host logs): CPU `243c899e35d981860710e22390030c29dd548116cfed1d049a3af3f9d105b0bd`; real PG old `5204d7c7ac38306fd2c2394ca106cbbd6cb33bfbf8da87dc61fb2626610ad6c8`, new `989d328e946d0f44624f6d2360915d3912725fae9f2a244f55f1e6c4cbf6fa8c`; first real Docker events `157bb7790bc2228f9c67ad478c04b5248de361b234e7f5430ede443f1aaf1e43`; final short diagnostic archive `8976180b726f2583cf7debdc4ab7566be10f868b31c52ce97d2104a0f543cca7`. All experiment resources were released; both devices returned idle.

The exact review branch on its immutable native parent independently passed 1,103 CPU regression cases (11 skipped) and the source-security guard on 599 files. Verification log SHA-256: `a3dc277864aff66d18ead48b34512780b413ea4202dc82e5da808399d2fa1980`. This is separate from the broader staged evaluation above.
