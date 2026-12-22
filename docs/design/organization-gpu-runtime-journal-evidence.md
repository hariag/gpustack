# Worker-local protected runtime intent journal evidence

This independent, unwired review adds a SQLite journal for one explicitly
enrolled managed Docker role. Protected source identity is pinned to
organization, cluster, lease, instance, allocation generation, Worker
principal and confirmed epoch, immutable model incarnation, approved plan
digest and daemon identity. One local instance generation cannot be rebound
to another lease, owner, plan, Worker epoch or daemon. Initialization is
explicit into a private owner-controlled directory; reopening a missing
journal fails rather than silently creating new authority.

Under SQLite full-synchronous transactions, a create or start intent is
persistent **before** a supported future runtime adapter may call the daemon.
Closing a fence blocks new intents but permits exact late acknowledgments
of operations already outstanding. An unknown or interrupted operation,
invalid identity, missing object record or empty inventory never become
absence. Complete local inventory is deliberately not a quota receipt.

Python 3.11.18 on 227 verified six cases in a no-device, no-network runc
test container (cached image only, no runtime socket) including real child
process exit in the middle of create/start intents, concurrent freeze,
bad object ID, duplicate physical identity, late result, scope substitution
and missing journal. The test container was removed; no runtime workload,
shared service or GPU was touched. SHA-256 test log:
`9f09f19bec9768f6298e75be9f0ec30efa260ef1872a7baf98cedfbedae5d545`.

The official Worker does not call it yet. The next step requires a
supported private daemon with authenticated actual identity, durable local
storage, an adapter controlling every create/start with no alternative
path, exact authenticated inspect by full ID and a safe independent
no-device test window. Without those, do not enable real release,
Scheduler admission or downstream RPC. Synthetic objects here test local
state transitions, not real object existence, daemon absence or drivers.
