# Dedicated protected Playground ingress (not wired into startup)

This review defines a private HTTP entry using native Server authentication,
route resolution, current organization ACLs, existing Worker reverse transport,
native quota admission, terminal projection and usage. It changes no Worker
HTTP routes and no package configuration. The default Server does not mount
the entry. The independent review launcher must explicitly assemble the real
remote Worker, a dedicated reverse-tunnel-only executor and one immutable
canonical route reservation. The app must have gateway and CORS disabled; the
outer operator ingress must be same origin, privately routed, and must not
rewrite or forward these URLs into ordinary endpoints. Until the actual
Server/Worker assembly is independently verified, do not enable the UI.

- GET `/internal/workspace-protected/v1/models`, marker
  `X-GPUStack-Workspace-Contract: native-review-2`.
- POST `/internal/workspace-protected/v1/chat/completions`, same marker and
  `Content-Type: application/json`. Both require an ordinary cookie login and
  one explicit `X-Organization-Id`, and one canonical decimal
  `X-GPUStack-Workspace-Actor` that must equal the verified cookie actor.
  This is a consistency condition, not an authentication credential. API keys, Basic/Bearer and Personal are
  unsupported. Response uses the native OpenAI-shaped results. Use
  `credentials: same-origin`, `redirect: error`, `cache: no-store`; refuse
  unexpected success headers.
- Only `model`, `messages` (one user text nonempty, at most 4096 characters),
  `max_tokens` (integer 1..128), and exact `stream:false`. There is no
  streamed partial response or cross-request idempotency promise.
- Catalog success means the enrolled, canonical route is authorized and has a
  vetted running placement and a currently authenticated local reverse
  connection. It is an eligibility observation, not a lease or a guarantee
  about subsequent Worker preparation. No prompt or prepared lease is made
  to browse. A lost Worker, renamed/replaced route, ACL or policy can make
  a subsequent submission return a denial or 503.
- Without an active operator cell or trusted execution authority, fail closed.
  The ordinary generic OpenAI route handler (including its legacy alias)
  denies the dedicated reserved model ID and original published name, even
  after review execution is withdrawn. Ordinary models are not admitted by
  the protected path. Do not expose other standard inference paths or a
  platform gateway from the private browser ingress. Default Server traffic
  is unaffected. The existing native writer is the single source for this
  private path; the exact-path legacy usage middleware does not match it.

## Gate before enabling a browser UI

Use one isolated Server/PG and the genuine authenticated CPU Worker; never
activate from UI flags or attach unvetted site ingress. Real login A Member,
A Owner, explicit platform Admin, and B; discover actual enrolled model only.
Call one Qwen request and read back exactly one native PG usage row scoped to
the consumer. Remove ACL or membership with the same session, withdraw
execution policy, drop the socket, use a wrong route and repeat as Personal,
missing/doubled scope, invalid API key, changed/missing/duplicated expected actor (including two
authorized users in one organization), and on a default-off/wrong gateway
Server: verify none performs ordinary or protected dispatch. Confirm ordinary
and legacy aliases cannot invoke the reserved model, policy withdrawal does
not lift that reservation, and unrelated permitted ordinary traffic is
unchanged. Confirm an approved route replacement with the same current label
is rejected, unsupported stream gets no dispatch, real token quota 429
retains its semantics, and no secrets/text enter proof outputs. Only then
test the exact released UI with Chromium on the same approved origin and
prevent late responses after scope changes. All fixtures must be removed.

## Candidate private prepare diagnostics

The independent diagnostics candidate records one bounded, structured
`workspace_prepare_rejected` line in the private authenticated Worker process.
It contains only the operation and attempt correlation UUIDs, a fixed phase
and reason enum, and optionally an HTTP status integer. No request headers,
credential or exception text, prompt, rendered payload, endpoint path, raw
HTTP content, or full engine URL is added. The external response remains a
generic 503 and a failed prepare cannot arm dispatch. No ordinary Worker
route, startup setting, UI token cap, or transport handshake is changed.

Run the targeted tests using the pinned project dependencies:

```sh
python -m pytest -q tests/worker/test_workspace_prepare_diagnostics.py
```

The case matrix covers enrollment, launch-before, engine I/O/media/size/JSON,
tokenizer response and shape, context limit, launch-after, payload encoding
and claim failures. Each rejection has one expected sanitized line and no
committed preparation claim; 5/64 success controls prepare normally without
warnings. A local source-extracted run substituting the engine and web
framework passed 15 denial and two success cases; its output SHA-256 is
`43977eb8ee43b94bbab25938a55c89da67af880f38b3d65c5ac07e9f892eff40`.
This is not a real Worker or full frozen-framework result for the new
candidate. Do not promote the browser review until an exact same-resource
HTTP/Chromium control reproduces and resolves the prior Worker prepare 503.
