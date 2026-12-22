# Private static Runtime trial: real import and admission, control preflight failed

A bounded 227 private scope used the already installed Ubuntu static BusyBox
and the exact read-only stream in
[fixture preflight](organization-gpu-private-runtime-tiny-fixture-preflight.md).
No shared image was imported or changed and no network/GPU/RDMA was used.

| Reach | Actual observed allocation / result |
|---|---|
| Private runc/vfs Docker and containerd ready | 1 MiB scope, root free 4920 MiB, data free 7800 MiB (idle cap 48 MiB) |
| Exact static rootfs imported on private daemon | 3 MiB scope, root free 4918 MiB, data free 7800 MiB (import cap 64 MiB) |
| Protected Runtime roles | **Not entered.** The no-capability control process could not execute the mounted frozen venv Python: Permission denied. |

No protected native pause/init/run object was created and no live
freeze/exact-ID typed absence was proved. This is **not** a capacity
test for the full workload. The setup failure is distinct from the earlier
image import's disk watchdog. The private Docker/containerd and config
were removed, the helper container did not remain, and host default
Docker/containerd IDs and bridge were unchanged. Root free space returned
to 4920 MiB; data stayed 7800 MiB. No official dependency, activation flag,
production service, or GPU was touched.

Supervisor log SHA-256:
`3679d638ab69f9a556bba07366a0774a39e25d00919bbc7bc1df2f338959f223`.

Before any separately approved last attempt, prove compatible absolute
Python and exact dependencies in the same nonprivileged harness without
starting a daemon. Use the ordinary verified owner of these private files
or a bounded read-only dependency subset, never widen their host ACLs
or mount the host Docker socket. Keep all previous resource hard gates.
