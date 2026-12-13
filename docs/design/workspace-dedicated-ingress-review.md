# Dedicated browser workspace ingress

This is a default-off OSS service factory for review, not a replacement for
the default server, enterprise middleware, or the legacy inference API.
Never mount the lab router in the default application. A deployment must
explicitly create the private service, run ASGI lifespan, and supply the
trusted runtime before installing a route. Installed GPUStack extensions
prevent startup, rather than bypassing their authorization hooks.

## Request and transport contracts

- Expose only the exact same HTTPS authority and the exact pairs
  `GET /v2/workspace-playground/models` and
  `POST /v2/workspace-playground/chat-stream`. No prefix catch-all, buffered
  chat, API keys, arbitrary destinations, redirects, request rewriting,
  authentication cache shortcuts, or fallback to `/v1`. Use a verified
  same-origin browser session and an explicit organization. Unknown paths,
  methods, and a service without an active lifespan do not reach admission.
- Terminate HTTPS at the gateway and connect to a private service listener
  over independently verified mTLS. Verify the configured upstream CA and an
  exact service DNS SAN. Verify the uniquely issued gateway client identity
  at the private listener. Do not trust forwarded transport or identity
  headers; use the actual ASGI scheme and exact authority. The dedicated
  worker connector is separately responsible for binding the live transport
  to the vetted attempt and placement; metadata alone is not transport
  proof. It must not honor redirects, retry, normalize original worker
  chunks, infer clean EOF from a terminal SSE frame, or reuse caller secrets.
- Keep authorization and every initial read bounded: 8s total admission,
  3s body within admission, 16 KiB body, at most 96 or 32 KiB parsed headers
  (whichever limit comes first), 5s worker open, 8s between worker reads,
  30s stream processing and 3s per peer write. An incomplete response is
  not a successful terminal record. The app cannot time the wait for
  unparsed headers. In addition, configure independently bounded header
  and request timers on the dedicated HTTPS listener and a finite route
  response limit. Inspect active xDS rather than assuming an accepted object
  is effective. See [Envoy timeouts](https://www.envoyproxy.io/docs/envoy/latest/faq/configuration/timeouts)
  and [Higress ingress annotations](https://higress.io/en/docs/latest/user/annotation/).
- Startup has a finite deadline and publishes the runtime only after it
  initializes; shutdown withdraws it before resource cleanup. Settings are
  immutable for a process. Withdraw the exact gateway routes and verify the
  active config before draining and replacing the private service, then
  verify the new peer identity and install the routes. Do not overlay a
  shared listener, hot-edit worker bindings, or add an unverified second
  destination. The TLS and trusted worker connector configuration is not
  supplied automatically by this factory.

## Acceptance boundary

The existing canonical role and worker checks still apply to every exposed
delta and to completion. A client cannot recall previously delivered bytes.
Revalidate route withdrawal and re-registration, clean/idle output on the
real gateway, and ordinary browser behavior before relying on this path.
Neither stream termination nor app shutdown proves physical worker
cancellation. This service does not write usage, enforce token quotas, bill,
or connect the existing frontend flag to the new path.
