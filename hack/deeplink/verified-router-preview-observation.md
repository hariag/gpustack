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
