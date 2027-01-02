# Read-only UCX route-dump preflight

Run `python3 hack/deeplink/ucx_netlink_preflight.py` **in the same Linux network
namespace as the test process**, before starting vLLM. It sends one
`AF_INET6 RTM_GETROUTE` dump request only to the local kernel, equivalent to the
IPv6 request in [UCX 1.22.0](https://github.com/openucx/ucx/blob/v1.22.0/src/ucs/sys/netlink.c#L286-L303).
No route contents, addresses or interface names are written to the output. No
route, device, IPv6 setting, sysctl or host library is changed.

| Output | Exit | Meaning |
| --- | ---: | --- |
| `coalesced` | 1 | One datagram contained at least one IPv6 route followed by successful `NLMSG_DONE`: the trigger for [UCX #12070](https://github.com/openucx/ucx/issues/12070). |
| `clean` | 0 | This sample had at least one route, with `NLMSG_DONE` in a later datagram. It proves neither that a different namespace behaves identically nor that UCX can transfer KV. |
| `unknown` | 2 | No usable sample, including empty routes, dump failure, truncation, interruption, timeout or I/O denial. Do not assume safe. |

Prefer an immutable derived image or a GPUStack-managed read-only overlay from
an allowlisted digest that contains the reviewed patched component; the stock
NVIDIA vLLM image digest alone does not describe the working runtime. Do not
generalize a patched UCX build to an upstream tag without verifying that the
fix is actually present, and do not make global IPv6 changes.

A future native resolver would bind the base/derived image and overlay digest to
an attested worker generation. Verify the libraries actually mapped by the
live process, including their byte hashes and effective UCX/NIXL version, not
merely paths, installed files or environment claims. Verify again when workers,
runtime images or the network namespace change. The server must authenticate
the worker reports and bind them to the exact role assignments and live
cross-host request receipts.

Keep the plain and composed profiles separate: record effective HMA state,
host and device KV layouts/strides, adapter direction/digest (such as
LBHNC→HND), and matching runtime compatibility hash per pair. Keep handshake
validation and fail-on-KV-load enabled. A successful plain profile is not
evidence that NIXL+LMCache can use the same HMA setting, and a Qwen3-0.6B
full-attention result does not validate other hybrid-cache models. The preflight
is diagnostic only: it does not set any feature flag or authorize placement.
