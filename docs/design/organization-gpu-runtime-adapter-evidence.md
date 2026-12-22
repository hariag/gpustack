# Protected managed Docker adapter evidence

This review composes a deliberately unmounted managed-role adapter with the
persistent Worker-local SQLite intent journal. It accepts only an injected
privately pinned Docker capability for the already authenticated assigned
Worker and approved exact model generation. It is not a Docker client and
cannot open credentials or discover/use a daemon on its own.

Before Docker create/start, it commits the respective local intent. It
requires the immutable complete Docker object ID, exact authenticated
inspection matching the approved placement and model scope, and the same
runtime/principal/epoch before and after. The local frozen inventory can
be considered absent only when every exact object gives explicit typed
NotFound on the same private daemon and the same fence/complete inventory
is observed again. An exited but existing object is not absence. Unknown,
errors, timeouts, inconsistencies and any outstanding create/start remain
unresolved. A local observation is not a Server receipt.

The adapter and underlying real SQLite journal passed 12 tests (six new,
six regressions) under Python 3.11.18 in an isolated no-device runc
container on 227. The Docker capability was synthetic; no runtime socket
or network was mounted, and the test container was removed. The probe
covered exact successful simulated create/start/absence; wrong daemon,
scope, object and Worker identity/epoch; lost response immediately after
simulated create/start; concurrent freeze; still-present, partial and
unknown exact inspection; plus real child-process exit after journaling
in the existing persistence tests. Log SHA-256:
`7fa91b9c94f662a1f3f3959d6626a8eafca0594275379296b978570073fc6204`.

Outstanding: the supported authenticated deployer must map real immutable
Docker IDs and actual typed state to this capability, ensure its daemon
cannot drift and its mutation paths cannot bypass the journal, and prove
that cross-scope/epoch events cannot reuse a fence. Only an independent
private no-device environment with sufficient scratch budget and a known
small image may run real Docker create→inspect→start→stop→delete→exact
NotFound. Hold accounting on every unknown; this commit neither mounts a
release route nor activates protected scheduling, Docker defaults, or GPU.
