# Dedicated organization terminal receipt review

This draft adds private building blocks, not an enabled feature. It does not register
an ingress route, provision production tables, set flags, or add billing behavior.
The unmodified public routes and legacy worker clients do not use the new transport.
Only the pilot's keyless, dedicated, single-worker, non-streaming lane is in scope.
A gateway cache marker, access log, or client header is not quota authorization.

## Isolated verification

Use an offline container with an exact TokenFlash candidate checkout/environment,
PostgreSQL 17.12 and no published ports, GPUs, or credentials. Prefer starting a
fresh database `org_adapter_qa` on the container's loopback port 55432, for the
isolated role `qa_local`. The tests recreate only the private quota-prototype
metadata in that database. Never point this harness to a real database.

Mount a known CPU-only llama.cpp b10362 installation at `/engine` and a compatible
Qwen GGUF at `/model.gguf`, read-only; mount a fresh writable `/state`. The test
starts its own model on a random in-container loopback port, detaches no persistent
service, and runs an actual direct TokenFlash worker HTTP client against it. Run from
the checkout with installed project and pytest dependencies:

```sh
python -m pytest --noconftest -o addopts='' -q -s \
  verification/org-terminal/test_live_receipt.py tests/server/test_worker_request.py \
  -k 'not actual_llama_worker_final_settlement'
```

Expected positive evidence in the native lane: actual CPU model receipt sent over
HTTP, 20 input + 32 output = 52 tokens, never charged to the model owner, then replay
does not reconcile again. Controlled direct HTTP receiver covers partial and
oversized responses, redirects, ambiguous framing, unsupported encoding, and
valid chunked responses. The authorization callback and owner/worker identities are
fixtures: this is a receipt path test, not production membership or credential
verification, trusted worker provisioning, or gateway/policy acceptance.

## Next product test

Bind one dedicated lab route behind existing successful native keyless authentication
and explicit organization context. Resolve live membership, exact canonical route and
worker placement using the existing private guards in a fresh database transaction;
issue no pilot permit without the trusted, runtime-produced exact request and tokenizer
attestation. Keep default-off and fail closed instead of falling back to ordinary routing.
Test a real session as a member, another organization, and a revoked member; assert zero
upstream requests for denials. Confirm the worker endpoint is operator-pinned and
authenticated before enabling remote traffic. Higress needs a separate mandatory
authorization/attempt contract for every protected request; no cache marker substitutes.
