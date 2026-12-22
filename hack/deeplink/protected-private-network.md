# Deployment-scoped private network: CPU experiment only

The owner includes principal, model, group, restart generation and Worker.
The Docker network is created fresh; no existing bridge is adopted. Readback
requires the exact returned network ID, a local internal bridge, the same owner
label, and only approved attached IDs. The role check requires the exact role
label and sole attached network, nonprivileged runc and no port publication.
Cleanup refuses a nonempty/misidentified network.

Reproducer receives a tar of the two Python sources and a preapproved local
anchor image ID. It starts a no-device, network-none anchor. Both a dedicated
containerd and the experiment Docker daemon run in that anchor's non-host
network namespace, using their own sockets, data and state. The launcher
verifies both PIDs, the Docker connection to the private containerd socket,
the absence of a default route, disk headroom, and no default-runtime
GPU devices. It can temporarily import exactly one already cached CPU image.
No public port, GPU, host bridge, new registry fetch or stock Worker setting.

On 227, two real nonprivileged CPU role fixtures communicated by HTTP on the
private internal bridge. The approved endpoint IDs and role/scope labels
matched actual daemon observations. No device nodes were visible and no
ports were published. Five adverse network readbacks were rejected.
The role containers, bridge, dedicated Docker/containerd and anchor were
removed. This is not model P/D, real GPUStack Server/Worker authorization,
formal Worker cleanup, or an integration with the registered publisher.
Those are separate prerequisites; the candidate GPU path remains disabled.
