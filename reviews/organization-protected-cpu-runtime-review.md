# Protected CPU inference contract (organization pilot, G8)

Review-only, not connected. No enrollment, default change, new endpoint, quota enablement, or new end-to-end accounting claim.

The Server must select an explicit operator enrollment from trusted configuration, never model environment or inference headers. Scheduler validation must consume an actual owned placement: exact organization, model, immutable image, eligible Worker, no accelerator allocation or requested accelerator selectors, and a single non-role instance. The Worker must revalidate the authenticated assignment and actual effective launch plan. A Router or KV conductor is not a CPU inference engine.

Before creation, enforce nonprivileged runc, no device mounts or requests, private PID/IPC, minimal capabilities and an exact trusted read-only mount allowlist. The current helpers normalize selected actual Docker inspection fields and stable identity labels, not the pre-create mount/capability policy or device visibility. For protected execution, take the exact executable from the normal Worker workload and retain live container ID, StartedAt and restart counts along the existing Worker generation fence. No legacy fallback for a rejected protected placement; non-enrolled workloads remain unchanged.

Actual isolated PostgreSQL, normal Worker registration, stock Scheduler placement, private Docker launch and a 20-token CPU response were observed, but the legacy single-model Docker workload did not satisfy the protection or identity contract. Do not count it as an accepted protected run or receipt. Final acceptance must verify the same stock-created workload has no accelerator or RDMA device nodes, matches the launch generation, and emits exactly one PostgreSQL usage detail for one real organization request.

## Isolated Stock Worker proof

An isolated operator acceptance harness assembled the opt-in G7 Server and Worker policies inside the normal applications. A real authenticated organization user made a public /v1 request against a stock Scheduler placement and the same stock-created protected Docker model. Normal Worker reverse HTTP prepare returned 200. The exact container/Worker/instance and observed restart generation remained associated with a 20-token response and one PostgreSQL native usage detail with matching response ID, attempt, consuming organization and usage. Actual runtime inspection showed nonprivileged runc, read-only root FS, nonroot, no requested accelerator devices, and all capabilities dropped.

A second admitted request completed private preparation; the isolated fixture stopped that exact engine after the dispatch opened. It returned 503; the uncertain 20-token reservation remained pending recovery, with no second terminal receipt, final settlement or usage detail. After normal membership revocation the public request returned 403 (no extra dispatch).

Carry the actual persisted restart count through the existing normal Worker singleton route. A missing count remains missing and is not silently turned into zero. The helper observes the normal manager and full Docker executable ID, rather than trusting a selected port. The acceptance wiring is a private harness, not automatic default activation or a substitute public endpoint. Production opt-in lifecycle wiring and operational rollback still require separate review.
