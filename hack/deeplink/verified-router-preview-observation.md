# Live Server preview against the verified vLLM Router artifact

Validation used the ordinary Server, independently registered standard Worker,
and locked gpustack-runner 0.1.34.post7 overlay. The approved physical A10
inventory was available only for utility discovery, with no host Docker socket
and no engine/container startup interface. PostgreSQL and Server ran without
GPU access, on a separate ephemeral private scope without public routes.

Three live authenticated requests were sent to the ordinary PD preview
endpoint: default NIXL, explicit version 0.1.17, and native KV Events.
The genuine Worker had kernel Linux x86_64, PD execution schema [1], and the
existing frozen-backend-family capability. It did not advertise operator
evidence capability.

All three results were mismatch/no token. The exact Router reason was
`router_catalog_image_unavailable` with `variant=multiple`, not a report that
0.1.17's image bytes were invalid or that there was no published Router.
Both P and D also reported unconfirmed version and unconfirmed NIXL
dependency for the custom image. These facts are not cleared by possessing
the verified 0.1.17 artifact.

The CPU selector against the same official Runner package can resolve a known
explicit AMD64 platform, while ambiguous platform input raises this class of
error. Do not infer the actual cause from that isolated comparison alone.
The normal next discriminator is a supported explicit official Router image
reference (legacy treats only its recognized upstream canonical ref as known),
versus inspecting the actual Preview's selected Router Worker/platform
evidence. Ready inventory is not proof of placement.

The stock source defines legacy 0.1.17 and native 0.1.18. Its stock KV Events
recipe can require the newer discovery path; this failed preview did not reach
that check. Do not present the cached 0.1.17 platform variant as 0.1.18.
No model, PD member, preview token or model GPU calculation was created.
The isolated resources were reclaimed; no existing service was modified.

## Recheck after the Worker became eligible

The live scoped Resolver reported one Worker, release `0.0.0`, with
`linux/amd64` as both preferred platform and the only eligible Router
platform. Its real catalog contained both architectures for 0.1.17 and 0.1.18.
The earlier ambiguity did not recur after this readback. This is evidence
against a persistent platform propagation failure, not proof of the cause of
the earlier transient failure.

| Official preview input | Router result | Final status |
|---|---|---|
| No Router pin | linux/amd64, official 0.1.18 manifest `sha256:80632c9e7e1a101dd2d1fb06678c6808a39cf366d326cff05f64383124a7021b` | needs_confirmation |
| Only backend version 0.1.17 | linux/amd64, official 0.1.17 manifest `sha256:cee5be1e3befa8784aa38ad1dfdfce5c121a9d067026d441988e25415404ba2e` | needs_confirmation |
| Only canonical legacy image reference | linux/amd64, no trusted manifest field on the custom-image path | needs_confirmation |
| Legacy explicit image + KV events | Prefill requires actual kv_events and kv_event_discovery capabilities | mismatch |
| Default 0.1.18 + KV events | Requires an evidenced vLLM >=0.31.0 Prefill image | mismatch |

Version and custom image are mutually exclusive normal RoleSpec input.
Both engine roles still report unconfirmed version and NIXL dependency.
Some mismatch previews can include a token; the experiment intentionally
never uses one, and token presence is not acceptance. No model or member
was created; the fixture verified cleanup of its own Server, PG, Worker
and isolated network. No retag, 0.1.18 image transfer, or GPU model execution.
