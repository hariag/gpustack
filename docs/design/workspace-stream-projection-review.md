# Workspace Playground: scoped realtime projection review

This phase adds an **unregistered, default-off** server helper. It does not
change the working browser lab's buffered response or the default inference
gateway. It does not persist any metering, settle quota or billing, or expose raw
engine records.

## Authorization and lifecycle

1. The embedding service supplies the already qualified immutable attempt:
   actor, consumer principal, canonical route and owner, local model, and
   dedicated worker. A trusted connector must bind its response to that attempt.
2. After initial reauthorization, accept only the bounded direct-worker
   Chat Completions SSE profile. Decode strict UTF-8 and recheck the same
   identity before every normalized text delta, including multiple deltas
   received together. No raw SSE, engine address, or completion identifier is
   sent to the client callback.
3. A completion requires one valid usage frame, a terminal marker, clean
   transport EOF and connector closure, followed by a fresh authorization check.
   The callback receives approved counts; internal evidence keeps the raw
   transport digest. An awaited send is not a browser acknowledgement.
4. Stop emitting on any missing permission, truncation, unsupported format,
   transport failure, or cancellation. No retry or different target is allowed.
   Data already emitted cannot be recalled, and a revocation is observed at the
   next authorization check, not guaranteed to abort an idle worker immediately.
   The validated buffered lab remains unchanged for users needing all-or-nothing
   disclosure.

The upstream worker profile is intentionally narrower than the [HTML event
stream standard](https://html.spec.whatwg.org/multipage/server-sent-events.html).
The future same-origin browser adapter must preserve request limits, keep a direct
awaited write (no background queue), handle transport disconnect under the
[ASGI HTTP contract](https://asgi.readthedocs.io/en/stable/specs/www.html), and
discard any unfinished UI response on revocation, scope change, or page hiding.
It must not silently fall back to the generic inference endpoint. Wide-deployment
latency and load, actual browser rendering, default gateway routing, and durable
usage are separate gates.

## Isolated acceptance

Against the pinned GPUStack review base on maas227, 34 direct tests passed.
Removing per-delta authorization made six tests fail. With a real signed user
session, disposable PostgreSQL organizations, and Qwen3-0.6B on CPU, A consumed
a model explicitly shared by B. Ten projected deltas reached the internal
callback; engine usage was 26 input and 11 output tokens. Removing the shared
grant after the first delta of a second request suppressed every later delta
and the completion. After revocation, another request could not open a worker.
The CPU process independently saw two requests; the PostgreSQL transaction,
synthetic declarations, containers and sockets were cleaned up. This is an
internal projection test, not a browser or production gateway test.
