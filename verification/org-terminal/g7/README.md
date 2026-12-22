# G7: scheduler-assigned Worker prepare and conservative recovery

The existing Server inference route is unchanged from the review coordinator's entry
contract. The optional Worker-only preparation router is **not installed by default**,
and no Server public endpoint, billing, schema migration or deployment is activated.

## Verified on the isolated CPU cell

A normal management login created the cluster, registered a CPU-only Worker reporting
its real memory and 2 GiB of reserved system RAM, and created the Custom deployment
through the normal API. The standard controller and Scheduler placed it on that Worker
with no GPU indexes. No fixture inserted or changed the placement row directly.

The test Worker harness consumed the real assigned row, started a CPU Qwen process and
reported readiness using its normal Worker registration credential. The Server's
existing authenticated reverse connection carried both private Worker-side preparation
and the existing Worker proxy inference on the same pinned instance/attempt. The
Worker rendered and tokenized the request, and enforced a cap of 5 output tokens.

A real organization member's ordinary `/v1/chat/completions` returned HTTP 200 and
15 input + 5 output tokens. PostgreSQL contained exactly one native usage detail with
the same upstream response ID, dispatch attempt, consumer organization, and token
counts. Then the real CPU model was stopped after a separate prepare: the public request
returned 503, its opened 20-token reservation remained unresolved, and it did not
create a usage detail. The official membership revoke operation subsequently denied
the member's request with 403.

An independent PostgreSQL verifier covers 16 concurrent open/cancel races, failed
cancellation transaction rollback, no reopened/redispatched reservation, day rollover
without changing a newer quota counter, and refusal to cancel an already journaled
terminal. Only a transaction that durably forbids dispatch may release an unopened
reservation as zero; open with no terminal remains uncertain.

Combined verify log SHA-256:
`eeb6007c25fca5d879f184beabbbc9d0c1a9e30ece65beabf3b3fbe410542722`.

## Limits

The Scheduler placement, Worker-authorized readiness, tunnel, CPU response and ledger
were real. The test harness launched the CPU engine on the assigned Worker; the
stock Worker Docker auto-launch integration, production automatic enrollment, and
vLLM/SGLang remote preparation are not proven by this run. The prototype adds an
isolated metadata fence for the recovery experiment, with no migration enabled.
