# Native organization quota ingress contract (review, disabled)

No alternate HTTP endpoint, debug header, session override, or seeded request identity.
Use the existing `POST /v1/chat/completions` handler and order the workspace path strictly
after normal `get_current_user` and `inference_scope`, before target resolution or dialing a
worker. Enable only through an explicit server policy scoped to a dedicated canonical
route, not via a client header. With the policy absent, existing behavior is unchanged.

1. **Human session.** A normal `/auth/login` cookie authenticates the actor. A selected
   `X-Organization-Id` is a selector, not proof of identity. For a protected selected
   workspace, use the normal live tenant resolver to verify active actor/organization
   and a current effective authorized role, including official group inheritance.
   Personal and explicit Platform are distinct. Missing/invalid/revoked protected
   scope must not fall back to Personal, Platform, legacy routing, or anonymous.
2. **API keys and existing traffic.** Resolve credentials via the existing auth
   funnel and use the resulting exact bound key row. For an organization-scoped key,
   its persisted owner is authoritative, never a caller-selected org; preserve normal
   key scope, allow-list, expiry and other existing isolation checks. A retired key
   must not become a session identity by falling through the quota-enabled lane.
   Initial pilot supports valid human cookies only. The enrolled route must reject
   unsupported credential classes rather than route them around quota protection.
   Other routes, legacy API keys and public behavior outside the enrolled route are
   unchanged; do not enroll any route that presently needs them. Separate follow-up
   for verified key support, SSE, tunnel and Higress.
3. **Authorization and dispatch.** Use the authorized canonical route ID/owner and
   consumer organization throughout. Check ingress ModelRoute ACL/visibility incl.
   documented cross-org publish/grant semantics; choose only the same authorized
   route's active local target and one approved dedicated worker. Bind the exact
   prepared worker payload, real tokenizer/rendered prompt and hard output cap; use
   server-issued operation and physical attempt IDs, not caller trace headers. A
   fresh live role, target and worker decision is required just before opening;
   an open permit isn't a guarantee of transport or peer identity. Only a vetted
   dedicated/verified worker peer may supply a terminal body. Preserve original
   normal response semantics for admitted requests; ensure bounded terminal JSON is
   journaled with exact consumer/attempt. A lost/incomplete response never refunds
   automatically. No charge tied to model owner's organization.
4. **Acceptance gates on isolated real HTTP + PostgreSQL + CPU worker.** Normal
   A/B cookie sessions, explicit authorized A, unauthorized organization B, no
   selector and role revocation using unchanged A cookie; count actual worker calls
   (exactly one positive, zero unauthorized). Also test platform/personal and public
   unaffected paths, policy-off parity and no receipt mutation, exact valid/bad/
   revoked API keys (no quota bypass on enrolled route, no change elsewhere), retry
   and native terminal restarts. Verify result request ID and usage metadata,
   immutable same organization evidence and incidental failure behavior before
   publishing any feature. Only then verify a real authorized organization usage
   detail endpoint; do not expose internal raw journal data or count synthetic
   authorized DTOs as end-to-end. A real usage payload requires a separate mapping
   into existing native usage interfaces, including their own role visibility.

## Current implementation gates

- **G1, native authenticated context: verified separately.** A disposable application
  and PostgreSQL login test, using only the normal cookie and organization management
  API, proved matching workspace selection, foreign scope denial and same-cookie member removal
  for the original `/v1/models` route. The management-only `/v2/models` still correctly
  denied ordinary Member. This is not a test of a chat dispatch.
- **G2, actual role-to-chat route: not wired.** The existing registered chat handler
  first checks per-user name authorization, then separately resolves a weighted
  name-based target. It does not share the canonical workspace route/owner selector
  with the prototype. For each enrolled deployment, inspect the route by an immutable
  server identity and prove all its names/aliases (including the supported legacy
  prefix) have one gate or are rejected. No content-based client opt-in; no fallthrough.
  Alias + legacy negative coverage is required before enabling any real quota policy.
- **G3, trustworthy bounds and peer: missing in the ordinary runtime.** The native
  Worker forwards a chat request but supplies no attestation before dispatch over
  the engine-rendered prompt, config revision, actual tokenizer or hard cap. A
  successful usage response is too late to reserve. The isolated Qwen test directly
  used the engine's render/tokenize capability; that is not a supported application
  Worker contract. Add a dedicated authenticated worker protocol using an approved
  endpoint identity and a pinned model/template/routing revision. The worker must bind
  the issued single-use prepare result to the exact JSON bytes and enforce the cap
  before execution. Report unsupported workloads explicitly. Do not forward the
  raw credential, trust mutable catalog address alone, or guess from text length.
  Desktop cookie authentication does not authenticate an HTTP Worker peer.
- **G4, exactly one native detail row: not wired.** The stock direct response
  middleware independently resolves usage scope after completion and has a best-effort
  fallback; that cannot mint the authoritative quota consumer. Reuse existing usage
  detail role semantics (e.g. owner/administrator scope) and make protected-pilot
  completion a single-source writer. An internal committable receipt identity and
  transaction/outbox must make one native detail row and one quota reconciliation
  retriable by the same durable key. Suppress the stock competing writer only after
  the exact pilot admission is established and ensure accepted/rejected/unknown
  outcomes cannot emit misleading duplicate rows. Unenrolled requests retain the
  original middleware. Do not expose a raw internal journal to bypass normal detail
  authorization.
- **G5, isolated product loop:** all G2–G4 must exist before enabling the test option.
  Verify real authorized inference with a complete transport and receipt, API-key
  owner/invalid-scope preservation, revoke A via the official API using the same
  cookie, and confirm captured Worker counts on the actual chat route. An owner or
  admin then reads exactly one normal usage detail row with its locked consumer
  and stable request binding; another owner and ordinary Member see only what their
  existing rights permit. Trigger a retry after PostgreSQL restart and prove no
  extra detail row or subtraction. If these adapters are missing, use the separate
  current live-auth and real-worker journal results, never present them as combined E2E.
