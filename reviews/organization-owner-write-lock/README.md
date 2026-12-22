# Organization lifecycle write review (staged, default behavior unchanged outside the affected mutations)

The durable invariant is defined over the effective identity graph, not row counts: an active, nondeleted user must be directly or transitively an Owner. A live organization token must not survive removal of the issuer's final effective membership. Multiple membership paths must be considered when evaluating an affected user.

## Batch 1: direct organization membership writers

- Serialize add, role update, and remove on the same organization principal row.
- Re-read effective authority inside that serialization order and re-evaluate the latest Owner set before potentially destructive mutations. Pending auth context may precede another writer's commit.
- A group's nondeleted edge cannot itself be an effective owner. A nondeleted, active USER must actually be attached to that group.
- Keep the existing direct-member owned key conflict; no implicit key deletion.
- The Owner-conservation claim only covers the writers sharing the lock. No UI downgrade/remove approval from this batch alone.

## Batch 2: cross-edge changes and API-key lifecycle

- Changes to groups and individual identities can affect multiple organizations. Serialize topology changes before deriving affected organizations, then lock affected organizations in stable ascending principal order. Do not hold an organization lock and acquire the topology lock afterward. Guard both new edge insertion and edge removal with the same ordering to prevent missed affected organizations.
- Validate all deductions while locked, before commit: group unlink/delete, individual deactivation (both PUT and PATCH), and individual delete. Preserve normal updates and login/SSO credential paths. Exempt only intentionally ownerless organizations from Owner-reduction checks when there was no effective Owner to lose; do not reinterpret an inactive account as an owner.
- Serialize tenant-scoped key creation/revocation with membership reduction, and re-resolve actor, active user, and membership after locks. Reject departure that would leave an issued key with no effective member unless an existing supported retirement action was completed; no automatic deletion or membership semantics change. A second valid group membership must be considered explicitly.
- Verify authorization and conflict responses using actual normal sessions and fresh PostgreSQL transactions. Do not claim coverage of external identity provider changes without identifying the actual producer and proving lock participation. Non-PostgreSQL transaction semantics need independent confirmation.
