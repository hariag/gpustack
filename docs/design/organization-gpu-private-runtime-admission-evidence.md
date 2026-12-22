# Private Docker live admission: stopped on storage guard

This is a **negative** hardware-free test of the runtime patch review
`9145fef97df69b1dbbb96831f38cc344bbaac094`, not a worker rollout. The
private daemon and private containerd actually reached ready with runc
and vfs in their own network namespace. Its private bridge reported
`192.0.2.0/24` and host default daemon/containerd PIDs and default
bridge were unchanged before/after. No public listener, inherited
Docker socket, RDMA/GPU or external network was used.

The agreed watchdog stopped this single attempt during the read-only
streamed import of the already cached 22.1 MB fixture image. The
preflight read back 4921 MiB root and 7800 MiB data, but estimation of
the transient vfs import was not sufficient for the running guard.
The watchdog enforced 120 MiB peak scoped storage and free-space
thresholds; the archived diagnostic does not identify which check
fired first. No workload container launched and no OS/device or
exact-object create/start/stop/absence assertion was reached.
The unique daemon/graph was removed, the helper container did not
exist after the attempt, and the host's storage returned to the
preflight readback. Clean-up did not touch the default daemon, a
shared image, or another workload.

Supervisor log SHA-256:
`91f9dc9834bc64707548b1c162283d29c5be50ba053fd32a368b75c3c109e989`.

Do not retry this image/driver combination with a smaller reserve.
Options for a new approved attempt are a genuinely separate volume
with measured peak directory growth, or a much smaller static
non-GPU fixture whose exact digest, filesystem and runtime options
have first been reviewed. Emit per-threshold measurement before
halting and preserve normal disk safety margins. An isolated Docker
object test still would not establish production Worker epoch proof
or create a quota authority. The cumulative policy review remains
`enforcement_active:false`.
