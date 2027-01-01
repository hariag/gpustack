# G3: dedicated Worker local engine preparation review

This is a default-closed adapter, never imported by the normal Worker or
Server routes. It does not provide a new endpoint, authenticate a remote Worker,
attest production data, or reconcile quota. The only supported fixture is one
operator-owned CPU llama.cpp b10362 engine on a private Unix socket, one known
Qwen GGUF, a pinned alias/revision, and allowlisted non-streaming text turns.
No shared cluster, GPU, or real customer request is needed.

The adapter renders and tokenizes on the actual engine, prepares exact UTF-8
JSON bytes including the hard cap, records the payload and rendered-prompt
digests with server operation and operator process generation, and sends
those same bytes once. Contradicting usage is rejected. This one-shot guard
is in memory, not a replacement for the earlier durable authorization,
journal, retry or Worker peer contracts. A matching DTO by itself is not quota
admission. On a real remote Worker the business code must prove the authorized
same instance, model/tokenizer/template revision, payload and peer before
enabling the feature. Do not expose the engine side endpoints to clients.

## Reproduce

Use an isolated CPU environment with TokenFlash and aiohttp installed,
read-only llama.cpp b10362 under `/engine` and a Qwen GGUF as `/model.gguf`.
Mount a fresh writable `/state` owned by the local app user, no host sockets
or GPU devices, and run `python verification/org-terminal/g3/prove.py`.
The probe starts and stops a dedicated engine with a private socket.
It observes 20 input plus 32 output and a separate 20 input plus 3 hard-capped
output. The second request may physically evaluate fewer prefill tokens due
to the engine prefix cache; the response reports logical input tokens.
Changed digest/operation, competing reuse and engine-restart cases are
checked on actual local transport. All results are from a separate ring,
not from the normal authenticated product request or native usage detail API.
