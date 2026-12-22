# Static private Runtime: final live boundary and isolated archive A/B

No production dependency or branch changed. The second separately approved
static live attempt followed an executable same-identity preflight:
nonroot owner could import Python 3.11, Docker SDK 7.1.0, exact candidate
Runtime and local journal, with a read-only dependency mount, zero effective
capabilities and no sockets or devices. Preflight log SHA-256
`1849d2115e9213de4aad33014bc0f2fe6d0a69509a1965501607aa496850101b`.

The final live attempt used a genuinely private runc/vfs daemon and
containerd, no host Docker socket, GPU/RDMA or outside network in the
control container. Stages measured idle **1 MiB**, import **3 MiB**,
native phase **16 MiB**; root free at least **4905 MiB**, data stayed
7800 MiB. Stock candidate reached its first exact pause start after
the native pause/init/run create and inspect stages. The call failed
in real runc because `stat /bin/busybox` returned Permission denied.
No successful start, runtime freeze readback, or typed exact NotFound
all-object test followed. This is not independent final attestation
of the three individual IDs. The dedicated daemon graph/control process
was removed with host Docker/containerd IDs and default bridge unchanged;
root space returned to 4920 MiB. Final supervisor log SHA-256
`14bdb006d6246c79f02368381c74dd03ab702772ea1435ea1fb452c47430c202`.

## Deterministic offline permissions A/B (no Docker daemon)

Same Ubuntu static BusyBox binary throughout: SHA-256
`bd8c35cdab9516d57ec336278142deec289911ad4a2d14e7abaf82c169403cef`.
Original archive contains only the applet executable header (0755).
Under root-owned GNU tar expansion with umask 077, the implicit
`bin` directory was mode 0700. Actual chroot execution as UID/GID
65534 in a separate no-network namespace returned code **126** and
Permission denied. Extracting under and executing as the same nonroot
owner still ran, which rules out a bad executable as the sole issue.

The [generator](patches/make_private_runtime_static_rootfs.py) adds
explicit root and `bin/` entries, both mode 0755, and retains identical
mode-0755 applet bytes. Two unrepeated builds were byte-identical;
corrected archive size is unchanged at **2,181,120 bytes**:
`3af28a347c94f3daaf43fa790304aaa6c228b57ad2eb18349382f4b86b0a6f1a`.
The original SHA-256 was
`3890e6b9e4102127522e9d5f7421cf74073b46640fd15e836e7e692ff2461077`.
Same extraction conditions produced root/bin/app mode **0755/0755/0755**,
and actual UID/GID 65534 execution returned code **0** and printed
`65534`. Both old and new extracted temporary rootfs trees were
removed. No mode change was made to any host directory or existing
runtime. Offline sanitized log SHA-256:
`a00405125f55047454d75d7684f57598aea68fcd65b1a350f4fb30bf312dafa0`.

Reproduce locally with a temporary directory using exactly the pinned
local applet and `python3 make_private_runtime_static_rootfs.py <new.tar>`.
Verify explicit modes via `tar -tvf <new.tar>`; if verifying the root-owned
extract matrix, use only a separate temporary rootfs and a nonroot identity,
never change host package/directory modes. This isolates a demonstrable
archive defect, not proof of Docker extraction internals or a completed
live Runtime gate. Do not re-run the private daemon in this window. A
new, explicitly authorized attempt can use the exact corrected archive
without changing identities, capabilities, shared images, or any budget.
Neither candidate is a product quota release authority.
