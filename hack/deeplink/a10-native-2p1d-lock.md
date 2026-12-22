# Native GPUStack A10 2P1D: version lock and readiness

## Go/no-go, 227, Beijing 2026-12-23 01:01

**No-go for a native model deployment today.** The important artifacts already
exist; disk is too tight for a second runtime content store, and the actual
Worker's protected compute/Router readiness contract has not run. Do not pull
or copy a full engine image, change Docker defaults, or clean another task's
data. The measured 4927 MiB available on root (also /tmp), 7927 MiB on /data, and
about 235 GiB available host RAM are point-in-time readings, not reservations.
Eight physical A10s showed 4 MiB/23,028 MiB used each, no compute PIDs. This
does not reserve a single card. The existing shared Server/Worker were running
with both original container IDs and health 200; they were not stopped here.

| Item | Locked exact build | Cached and verified status |
|---|---|---|
| Engine image | OCI manifest `sha256:37177d4f80e532a6caec65a686b8c9d36b95799c73516eaa75ee1745450518a0`, config/image `sha256:26a0b9eeec3868f7084e94a4075483340046a311f246868405bbe4882876bdff`, linux/amd64 | 28,558,238,721-byte local shared image; archived original manifest and local RepoDigest/config verified. It is the experimental cache image, not the official Runner catalog build. |
| Engine dependency | CPython 3.12, vLLM 0.33.0, NIXL 1.5.0, PyTorch 2.14.0+cu130, CUDA 13.0.2 | Same exact cached image reported these builds/imports in strict CPU-only mode. Earlier genuine 3-GPU loopback model receipts came from this image under the host's default nvidia runtime, not the new protected runc launch. |
| LMCache native package | Official 0.5.8 x86_64, CP312 wheel `sha256:4ec775bda3a8c5f1f5b1ef0bbc441b666db86b57c3c2a7bcba47a4f6550b07cd`; release commit `651617efcd556edf27387b646997869a2805fad2` | Clean original 17,734,271-byte wheel is already cached, and local SHA-256 matches [the publisher-attested PyPI artifact](https://pypi.org/project/lmcache/0.5.8/#files). Base image instead ships 0.5.7.post1. Do not install the separate optional `lmcache-nixl` package unless a distinct L2 `nixl_native` recipe actually needs it; these P/D roles use vLLM's own NIXL connector. |
| Prior experiment overlay | 0.5.8 extracted tree, about 82 MiB | Historical wheel RECORD verified 792 hashed files; 2 intentionally changed modules, one lookup fence and one retrieve fence, reject a deprecated daemon epoch. The modified tree is evidence of the earlier experiment only, not the clean official package. See [earlier true Router receipts](https://github.com/hariag/DLRouter/commit/83a86492df3331c5287478e23acb67c538f17e3e). |
| GPUStack runtime/Docker | Runtime 0.2.13.post2 wheel `sha256:b946abaff2f1d4abf6a21ed0c6cd7313cb659b4934d39e48130e39a71a9ee2cd`; Runner 0.1.34.post7 `sha256:62a9920d8cd4d7adb492b28d31b0dc8ffe454de42e75495b1ac5e7e3f6c0f8cb` | Cached runtime matches [official PyPI wheel hash](https://pypi.org/project/gpustack-runtime/0.2.13.post2/#files). PyPI provides no attestation for that runtime build. Official Runner locked artifact was used to resolve the real Router preview. Protected create/retire runtime labels are locked to this ABI. |
| Baseline Router | Official vLLM Router 0.1.17 linux/amd64 manifest `sha256:cee5be1e3befa8784aa38ad1dfdfce5c121a9d067026d441988e25415404ba2e`, config `sha256:7e4d05e978f62c9c09d79f5ee189e9b6bfebcfda0866b3df2b0a449ea0fceb6a` | Fully verified and imported, 266,419,817-byte local image. Explicit version-only stock preview selected this exact manifest; default preview now selects 0.1.18, which was not imported. Do not conflate this vLLM Router with official DeepLink DLRouter; the separate owner's request-aware DLRouter adapter remains experimental. [Actual preview boundaries](https://github.com/hariag/gpustack/commit/9ebbc0c39e4035ae749749a76ef9dab370cb34e9). |
| Model | Existing Qwen3-0.6B read-only lab cache | 1,449 MiB, reuse in place; no duplicate. Prior model used fp16, context 2048 and approximately 7.04 GiB target per A10 at fraction 0.32. The measured old loopback data is not an SLO or a reservation for the protected paths. |

Host NVIDIA driver is 535.129.03 and nvidia-container Toolkit 1.11.0.
NVIDIA's [forward-compatibility support table](https://docs.nvidia.com/deploy/cuda-compatibility/latest/forward-compatibility.html)
lists 535 with the appropriate CUDA 13.0 compatibility package for data
center GPUs; the cached image itself explicitly declares a compatible 535
branch. This is not a reason to change the host driver, nor evidence that
the required protected runc computation path will bind the correct libraries.

## Minimal path once the exact gates can be satisfied

1. **One device, no model.** Seek an isolated bounded, explicitly approved
   window with root start above 4,900 MiB, runtime floor 4,400 MiB and
   /data at least 7,500 MiB. Verify disk again just before launch, and
   reserve one specific idle A10 UUID independently of inventory. Reuse the
   authorized cached content store only for newly owned objects; none of
   the existing model services or their files are necessary inputs. Verify
   runc, actual single UUID, nonprivileged readonly execution, no extra
   device/socket/host-network/port access and CUDA compatibility library
   resolution in the exact approved compute image. Preserve normal shared
   service IDs, readiness and complete cleanup. An inventory-only utility
   probe is not this compute-boundary acceptance.
2. **Native static 2P1D.** Only after the preceding gate, use normal Server
   model preview/commit and Scheduler, then read all actual committed
   revision/member/actor and allocation facts. Needs three distinct approved
   UUIDs, verified Router inside the appropriate private routing topology,
   real per-role readiness, proven Router-to-peer HTTP and NIXL transfer with
   no host side service fallback, plus a proper native plan/Worker ownership
   assertion. Existing package/CPU tests cannot substitute for this. Keep
   stock KV-events and requests with cache ownership disabled until their
   product adapter is separately ready.
3. **LMCache owner 2P1D.** Start from the clean official wheel. A small
   private build layer or owner-controlled read-only extracted mount can
   reuse existing host cache; never copy the 28.56 GB base into a new private
   daemon. Approved final runtime must bind the actual resulting digest
   (or measured mount and executable), not only installed package name.
   Use separate generation-owned daemon network identity and fresh trusted
   daemon auth, exact same native-request-ID/all-rank success receipt and
   actual Decode NIXL consumption. Exercise cold, each hot Prefill, expiry/
   restart and denied/stale receipt controls without a Decode increment.
   Only if the clean package cannot provide the observed restart protection
   should maintainers carry a narrowly audited LMCache change in an official
   fork, labeled separate from public upstream.
4. **Retirement.** Normal Worker/API delete and both health monitors; require
   exact cleanup of each role, cache daemon and owned bridge, leaving no
   experimental GPU context. If any stage fails, stop that stage; preserve
   evidence, withdraw the scoped claim and restore only explicitly paused
   existing services.

## Clean official LMCache restart-auth proof (strict CPU/no devices)

Inspection of the historical modified tree against the clean cached PyPI
wheel found **only** 6 added lines in MP Lookup, fencing old request epochs,
and 5 in MP retrieve, fencing stale transfer access. Their former behavior
does not make this patched tree equivalent to an official artifact.

On 227 the pinned base with the attested 0.5.8 wheel extracted into ephemeral
private tmpfs actually ran **two successive official native ZMQ daemons**,
with different generated per-generation native credentials, the same
isolated loopback address, no GPU or RDMA device nodes, and no loaded model.
The official roundtrip client succeeded with the current credential on each
generation. The previous credential produced a real `PermissionError`, and
it could not submit a lookup even with the same prior request ID. A query
for that request in the fresh empty daemon returned zero, and an authorized
fresh lookup of it also returned zero. Neither generated key was logged or
persisted outside the private tmpfs. Both daemons and client processes
exited on cleanup.

This is a real daemon protocol/credential fence, **not** a populated GPU
cache, actual KV transfer, all-rank consumption receipt, or proof of no
Decode counters under a CUDA failure. Query status zero also describes a
miss, not a stronger claim of cache residency. The next protected GPU test
must pair this native auth fence with the existing same-request actual
transfer receipts and explicitly verify Decode has no extra external work
after a denied stale/pin case. No LMCache source change or fork is needed
for the capability demonstrated here. Replay is
`reproduce-clean-lmcache-epoch.sh` with the already cached official wheel.

### Real single-device compatibility checkpoint (not a model test)

Run `bash hack/deeplink/reproduce-a10-single-device-abi.sh <approved-A10-UUID>`
only on the isolated/approved node with the exact cached image. Prerequisites:
4,900 MiB available on root, 7,500 MiB on the Docker data volume, no GPU compute
processes, and no conflicting reservation. The 64 MiB tmpfs is memory-backed;
there is no pull, layer or weight copy. The container is retained only long
enough to inspect and start once; recovery must delete only the matching owner
label and exact container ID.

227 actual gate, 2026-12-23 Beijing time: Docker readback at PID 0 checked one
explicit NVIDIA UUID, restricted capabilities, runc, read-only, non-privileged,
without a port or network. An initial malformed CLI DeviceRequest was rejected
and removed before starting. The corrected request exposed one physical A10
and only its GPU device node; NVIDIA NVML independently returned the exact
host PCI bus and UUID. There was no DRI/KFD/RDMA device. Torch 2.14.0+cu130 ran a
real CUDA tensor sum of 1480, compute capability 8.6, reporting 23609475072
bytes; CUDA driver API version 13000, physical driver 535.129.03, mapped
libcuda.so.580.95.05 and libcudart.so.13, image metadata vLLM 0.33.0. The host
kept the existing Server and Worker unchanged and running; the one owned
container was removed; no GPU compute process remained. Remaining filesystem
availability: root 4922 MiB, data 7927 MiB. This is affirmative ABI evidence
only; the Server/Scheduler did not assign this utility container, no model or
network role was started, and it does not validate formal 2P1D or LMCache GPU
reuse. The reproducer generalizes the host PCI and device minor readback;
validate placement and health independently before any model startup.

### Decision before the first authenticated model role

The model-only follow-on is **not eligible at the measured free space**. The
latest headroom above the floors is 522 MiB on root and 427 MiB on data.
A replay cannot copy any base (28.56 GB), model (1,449 MiB) or the cached
Router image (266 MB), even temporarily. The historical 3-GPU loopback used
one cache-only engine container and bypassed formal assignment; it can supply
the prompt, expected per-request receipts and model flags, not admission.

For the next one-role pilot, budget: root 128 MiB scoped PG, 128 MiB
control/Worker and immutable temporary source, 64 MiB bounded logs, 64 MiB
run-specific manifests/telemetry, and 216 MiB concurrent-operation reserve
(600 MiB total; require at least **5,000 MiB** above used space before allocation
with the 4,400 MiB ongoing floor). The 600 MiB is a proposed engineering
reservation, not observed product consumption. Data start at least **8,100
MiB** (600 MiB above the 7,500 MiB floor) and retain no new writable engine
layer: use the approved cache only; explicitly bound compile/cache temp
writes in isolated tmpfs after a real preflight. Historical independent
Docker/control scopes consumed up to about 800 MiB on root, so they do not
qualify under that 600 MiB budget unless measured and provisioned separately.
If role logs or JIT cache cannot be bounded, provisioning must stop until
they can be bounded or more isolated capacity is available.

Separate admission gate: the normal isolated Server preview must approve the
actual engine artifact and producer role, honor the ready authenticated
Worker's exact executable capability, and issue real committed placement
before a protected publisher can select a single card. Required binding is
actual tenant/model/revision/role/actor + UUID on the private network, not
a manual model manifest or inventory-only Worker. The first model role must
have private native health and exact retirement, with public routing left
unavailable while any other expected member is missing. Do not claim cache
capability from the base LMCache 0.5.7.post1: use the reviewed, digest-pinned
unmodified 0.5.8 mounted/read-only path with a new private daemon credential
per owner generation when subsequently testing the owner 2P1D path.
