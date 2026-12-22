# Native organization ingress: isolated integration evidence

The existing public server `/v1/chat/completions` is the only endpoint used by the
member. The candidate does not register an executable pilot or opt-in policy by
default. Other routes still use ordinary authorization and metering. No schema or
commercial billing is activated.

The isolated PostgreSQL 17.12 / CPU Qwen integration test registered the Worker and
organization identities through the existing management APIs. It used a real signed-in
member, current organization authorization, a database-backed placement, the stock
authenticated Worker reverse tunnel, and the existing Worker model-instance proxy.

With explicitly enrolled test placement and the isolated CPU preparation adapter:
- The enrolled request returned HTTP 200 with 22 input and 3 output tokens.
- PostgreSQL held exactly one normal usage detail; its upstream response ID and usage
  matched the actual response. No second legacy metering path was invoked.
- Disabling execution returned 503 before preparation. An injected interruption
  returned 503 without an additional usage detail. Removing membership returned
  403 without another dispatch. The non-enrolled control retained ordinary 404.
- Earlier independent tunnel/Worker verification covered exact-attempt replay and
  stale generation refusal.

The legacy usage middleware only skips non-streaming chat accounting when the same
request and operation hold a server-local proof of a committed detail and an exact
matching response body. A missing proof, wrong body, or different operation retains
ordinary behavior. This does not silently convert failed requests into successful ones.

The smoke test uses disposable fixture placement and an in-process CPU preparation
adapter over actual engine and Worker I/O. It does not prove stock scheduler placement,
a deployed remote preparation protocol, or commercial charging. The verified log
SHA-256 is `492d6e1ca848d4df970dd7b005cecb38c9d3eba45b0d12db13d3415a0a1bd914`.
