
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
