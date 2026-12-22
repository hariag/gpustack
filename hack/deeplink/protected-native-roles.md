# Protected native role gate (experiment, not connected)

The Worker must derive the expected image ID and accelerator UUID from an
operator-approved immutable profile plus a fresh, authenticated deployment
binding. Never read that policy back from the Docker object and treat it as
approval. A prospective role must be bound to its model, tenant, instance
recreation epoch, and Worker placement. A non-root identity and only explicitly
approved bind mounts are mandatory.

The verifier does not create containers or start them. No GPU role is enabled.
DockerDeployer in runtime 0.2.13.post2 creates and immediately starts pause,
init, run and restart-sidecar objects in one operation. Its create-option hook
is before Docker creation, and does not cover the pause container. A product
integration needs a deployment-scoped runtime entry with a before-start
readback for **all** components, no alternate start/restart path and cleanup
when readback fails. Stock settings and default launch paths are unchanged.

A Docker CPU fixture with runc, private IPC/cgroup, network none, no devices,
private read-only bind and no capabilities was inspected on a real daemon
without ever starting. The final fixture overrode the image's declared
/var/lib/gpustack anonymous volume with a known read-only bind; an earlier
unapproved implicit volume was correctly rejected. Nine changed readbacks
were rejected (privilege, host network/PID, runtime, writable root,
direct devices, all GPUs, unconfined seccomp, SYS_ADMIN). This verifies
the inspected create configuration, not one real GPU or GPU isolation.

Further gate: after a negotiated runtime API can enforce this admission,
verify real UUID-only NVIDIA injection and the actual in-container device
nodes with one otherwise idle GPU before any model starts. No RDMA devices or
host IPC/network may be added to get a passing result; approved later profiles
must explicitly model scoped inter-role communication. No claim of product
standard-API GPU testing follows from this CPU fixture.

## Separate all-component transaction candidate

`protected_docker.create_verified()` is an opt-in new entry, not a mutation
of DockerDeployer. It creates only fresh objects, verifies **all** returned
immutable IDs and corresponding profiles before the first start, then rechecks
before each start and runs pause ºw^~)Þv init"éÝyø§yÒ run"éÝyø§yÒ restart. Failure removes only
objects created and recorded by this attempt. The future Worker adapter must
supply an owned Docker SDK collection and an init outcome function that waits
with a deadline and raises on every nonzero exit. A late guard failure after
any already-approved start triggers cleanup, not an assertion that nothing
started. An actor with independently granted Docker authority remains outside
this transaction's isolation model.

With the already approved local CPU fixture image, run from repository root:
```sh
PYTHONPATH=. python3 -B hack/deeplink/probe-protected-transaction.py <approved sha256 image ID>
```
The real 227 Docker daemon passed four no-device fixture components.
Their processes each exited 0 after explicitly checking that NVIDIA, RDMA,
KFD and DRI nodes were absent. The adverse readback corrupted the final
component's inspect observation only (the actual daemon never created a
privileged object): all four actual objects were created, none started,
and every object was removed. Positive objects also removed. The probe
exercises the entry using a Docker CLI-backed object adapter; it does not
register a real Worker deployer, use GPU or exercise real pause networking.
