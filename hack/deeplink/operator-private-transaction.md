# Protected per-plan private Docker transaction

The same staged transaction now verifies all locally approved plan members
before starting any member. Before each start it re-reads the exact created
object, enforces the private-bridge approval, and calls the Worker authority
gate again. After start, it requires the actual exclusive endpoint on the
same immutable bridge before returning that role to its caller. Any exception
removes only the objects returned by its own creates. The network owner is
responsible for closing the same now-empty bridge.

Verified in an isolated Docker + private containerd and separate network
namespace with no default route, using only an already-cached, small,
immutable Linux/amd64 Python fixture. This was not a standard GPU model,
Router, RDMA or vLLM launch. Both CPU roles validated the absence of
NVIDIA/DRI/KFD/InfiniBand device nodes; one obtained genuine private HTTP from
the other. No host port was published.

* Valid: two starts, expected HTTP bytes, exact cleanup.
* Wrong role-in-network label: zero starts, both exact containers and bridge removed.
* Worker authority simulated withdrawing between both starts: one start, all
  exact containers and bridge removed. A real GPU Scheduler/Worker authority
  withdrawal was not exercised by this fixture.

For replay, pass a tar with the four Python modules
`operator_network_gate.py private_network.py protected_profile.py protected_docker.py`
under `gpustack/native_prefill`, plus `hack/deeplink/probe-operator-private-transaction.py`
on stdin to `reproduce-operator-private-transaction.sh`. Its argument is the
approved small cached CPU anchor image ID. This does not enable any Worker
operator capability. Full integration still requires the same Worker-owned
publisher to rendezvous protected deployment roles and close the network on
ordinary deployment retirement; no external/public route can substitute.
