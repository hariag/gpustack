# Registered protected publisher (experimental, defaults to absent)

The ordinary ServeManager registration supplies the workload plan and
authenticated owner/restart checks. Only preinstalled Worker-local exact
registrations select this publisher; no public model field registers it.
A claimed workload cannot fall back to the stock launcher or adopt an
already-existing container without a stronger inspection path. The current
publisher only admits CPU fixtures. GPU policy and daemon restart sidecars
are rejected, not silently stripped. No private model network is enabled.

For each component, the transaction pins actual Docker readback, including
the version-locked runtime labels that the normal Worker status and deletion
queries use. Before each start, the publisher rechecks the current registered
Worker generation, process identity, selected principal/group/spec, and the
ordinary Server-side assigned PD role authority. No owner/key contents are
sent to a worker container.

Tests run on 227 with the local pinned CPU image and explicit runc:
- 730 normal Worker lifecycle and management HTTP tests passed, 11 skipped.
- Real Docker: all three per-plan fixture containers matched the runtime
  workload selector and preserved model/worker/restart labels. Each fixture
  ran with no GPU, RDMA, KFD or DRI device nodes and was removed by created ID.
  A missing assigned-authority readback caused zero starts and removed all
  objects. The actual daemon was used, but the authority client was a fixture;
  formal Server/Worker lifecycle including real active authority and formal
  Worker cleanup of these real objects remains unverified.

Next product gate: register this publisher only from an approved Worker
operator profile, validate readiness and cleanup through the normal runtime,
then design a deployment-scoped, non-public private network/explicit gateway
path. Never enable GPU because CPU-only readiness passed.
