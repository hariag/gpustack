# Organization GPU reserved-memory policy review

This control-plane review is separate from active Scheduler, Worker launch, release, and inference. It never enrolls a model or reports an active enforcement capability. It creates no table, adoption or data repair, does not update placement/reservation rows, does not alter default organization behavior, and supplies no public UI. An explicit dedicated native Server operator setting `GPUSTACK_ORGANIZATION_GPU_QUOTA_MANAGEMENT_REVIEW=true` is required, with gateway disabled and already-installed PostgreSQL schema. On other server modes or with the setting disabled, these routes are not mounted.

## Request and scope

`GET` and `PUT /v2/organization-gpu-quotas/{org_id}` require exactly one canonical `X-Organization-Id` matching the URL and normal tenant context from a signed USER session cookie. No global fallback, Basic/bearer or API-key credentials, system credentials, or built-in platform/personal organization. A fresh active effective Owner of that exact organization can read; a fresh platform administrator has explicit matching-scope read and write. A Member is denied. Writes use the shared identity topology lock, then the actual active organization row, then the existing policy CAS; this path never locks Worker/ModelInstance or calls a Scheduler. The UI is out of scope until the real enforcement contract and operator lifecycle are reviewed.

`PUT` accepts only canonical decimal strings `{"expected_revision":"0","limit_bytes":"1073741824"}`; both are bounded by PostgreSQL signed BIGINT maximum. Strings avoid JavaScript rounding. Revision 0 is the initial CAS token, 0 bytes is a valid cap, next successful revision is previous + 1. Stale/reconciliation/exhausted revisions return 409; malformed body returns 422; an unsupported route or unapproved organization is 404; no authorization returns 401/403. A failed or uncertain write is not retried automatically.

## Projection

A single PostgreSQL statement reads the policy plus durable unreleased leases of the owning organization. Each active lease must still be bound to an actual owning cluster, not just visible/granted inventory. This schema is one aggregate cap **per owning organization**, not per cluster; cluster ID remains placement/ownership evidence, not a policy key. No inventory or live GPU usage estimate is involved.

The payload is `organization_id`, `revision`, `limit_bytes`, `unreleased_reserved_bytes`, `stop_observed_unreleased_bytes`, `policy_headroom_bytes`, `mode="review-policy-only"`, and `enforcement_active=false`. Numeric quota fields are exact strings, or null for an unconfigured organization; unconfigured revision is "0". No hold is implicitly released: the separately reported stop-observed bytes are a **subset of held bytes** with at least one durable member stop confirmation on the unreleased cohort, not completion or the total volume waiting on an unobserved stop. Lack of a stop mark does not mean a process is running. Reconciliation violations refuse instead of partially returning or quietly dropping charges.

Reducing the policy below held bytes leaves reservations, revisions of their workload, stop evidence and released history untouched. Headroom is just policy-minus-held floored at zero; it does not prove physical allocatable capacity or a real quota admission. A management success is not a placement or an enforcement toggle.

## Independent acceptance boundary

Use real PostgreSQL and ordinary authenticated stock Server requests for default-off/option-on, direct/inherited Owner vs Member and explicit platform Admin; mismatched/duplicate header, session revocation, initial and stale concurrent CAS, exact BIGINT round-trip, and reducing from nonzero to zero with existing active/partially stopped/released evidence and a second organization's policy unchanged. Use a clean synthetic fixture without runtime/GPU. Prove source and DB tests independently, and wait for active scheduler, stop confirmation/reconciliation, GPU hardware and paired UI acceptance separately.
