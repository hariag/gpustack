# Cached lab engine evidence (preview only)

* Two existing release archives of the same raw Docker v2 manifest agree on
  `sha256:37177d4f80e532a6caec65a686b8c9d36b95799c73516eaa75ee1745450518a0`.
  The declared config matches both local Docker lookups (by RepoDigest and image ID):
  `sha256:26a0b9eeec3868f7084e94a4075483340046a311f246868405bbe4882876bdff`.
  Linux/amd64, 86 compressed descriptors and 86 equal cached diff IDs; canonical
  digest of the cached ordered diff ID list is
  `1ae42d6a8595aa7713dd7eb71ea0f109d33d95d47c8dd86787a0f9cffdc6343c`.
  The original loopback registry HTTP fetch timed out, so this establishes the
  archived manifest and daemon cached identity, not a new registry/blob pull or a
  signed official GPUStack Runner build.
* Running the exact cached image through explicit runc, no network, read-only root,
  drop ALL, no new privileges, no GPU or RDMA device nodes, imports vLLM 0.33.0,
  NIXL 1.5.0, its actual packaged NixlConnector (NixlPullConnector), and Torch
  2.14.0+cu130 (CUDA build 13.0). KV events modules are present. This is not a
  live authentication/discovery/event or native CUDA-kernel check. The exact
  image includes LMCache 0.5.7.post1, not the 0.5.8 overlay used in the earlier
  request-bound model experiment. vLLM warned the older vllm._C namespace is
  absent; extension metadata contains _C_extension and _C_stable_libtorch.
* The private proof gate additionally requires a genuine eligible Worker
  capability and the protected launcher to verify the model image and approved
  placement. Package versions, even exact digests, do not substitute for those
  conditions. No model or GPU runtime policy was enabled.

Use `probe-engine-oci-identity.py ARCHIVE REPOSITORY EXPECTED_MANIFEST` on the
Docker host with the existing cache. Replay the import script as stdin of an
existing image under explicit no-device runc/network-none mode, with a small
temporary NUMBA/XDG cache. Neither script saves, loads, downloads or retags
images.

## Authenticated Server preview negative control

The preview replay accepts two additional arguments: the six-file candidate
source archive from `f53dce9e` (only its operator facts/catalog, role resolver,
mode resolver, PD schema and scheduler platform modules) and the JSON result
from the no-device engine import probe. No optional settings are changed on
the ordinary replay path.

Real 227 Server and PG used the candidate code only in their own isolated
scope; the separately registered standard Worker supplied three physical
utility-only inventory identities and did not advertise the protected operator
capability. The same authenticated owner sent the same ordinary preview with
and without an owner-only, short-lived evidence file. The loaded file existed
and both scoped fact lookups matched, but both previews retained the
Prefill/Decode version and NIXL unconfirmed reasons. The Server exposed no
operator runtime pin. No commit request, active model or member was created.
The fixture reclaimed its own Server/PG/Worker/network on exit.
