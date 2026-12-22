# Reproducing the protected organization Playground review

This is a bounded isolated acceptance workflow, not an operator guide for
enabling a production path. Use only approved synthetic accounts and an
isolated CPU workload. No test requires a GPU, new model downloads, an
external ingress, existing customer data, or an existing application DB.

## Pin source and inputs

- Native protected-only ingress baseline:
  `b4b5c81833e0c3e0f996a607938ac3463b17bea5` (native-review-1).
- Expected authenticated actor update:
  `249ffef9c7e4f1e400a176fb870735f7c0445e79` (native-review-2).
- Independent UI review:
  `hariag/gpustack-ui@ca336d6a7fd5b8fe563919ac7e1a50cefd3d274f`.
- PostgreSQL 17, frozen application dependencies, a locally inventoried
  CPU-only OpenAI-compatible Qwen model and its matching CPU engine. Reuse the
  existing registered isolated Worker + protected remote preparation arrangement
  from the G7/G8 verification track. Record exact local artifact identities
  before running; do not substitute a mock OpenAI server. The fixture uses the
  actual Worker prepare/guard components and authenticated reverse tunnel;
  it is not a verification of ordinary persistent Worker program startup.

## Bounded procedure

1. In the frozen backend environment run
   `python -m pytest --noconftest -q tests/api/test_workspace_protected_ingress.py`.
   Confirm an ordinary application does not mount the protected path, the old
   contract cannot activate it, and the protected request refuses absent,
   duplicate, malformed and wrong actor selectors.
2. Start a one-use PostgreSQL and normal Server using the stock auth,
   management, scheduler and Worker registration mechanisms. Use the default
   application DB migration, separately from any real DB. Seed two synthetic
   organizations, A and B, and both a real A Owner and A Member, with their own
   logins. Register and ready one CPU model and its approved cluster, Worker
   and exact persisted route under B; grant A access using the real route API.
3. On that dedicated gateway-disabled Server, only after the exact route,
   model, worker and cluster have been independently qualified, use trusted
   assembly to build the real `NativeWorkspaceExecution` with reverse-tunnel
   policy and the enabled `WorkspaceRemoteNativeWorker` from the same Server.
   Bind `ProtectedIngressCell` to the exact published name and persisted route
   ID, call `mount_protected_workspace_ingress(..., reserved=cell)` with the
   trusted live cell supplier, and make only the protected ingress available
   to this isolated browser origin. Do not enable CORS or map it to a stock
   inference endpoint. Include the two ordinary login/catalog management
   reads needed by the UI. Remove the live cell independently; do not remove
   its immutable route reservation while the test application is running.
4. With fixture-only normal JWT logins, check both A actors can browse
   the protected eligible model with their own `native-review-2` selector.
   Replace the browser cookie with the other A actor and submit using the
   captured, prior actor selector. Require 403 despite the new actor being
   allowed the same model when selected correctly. With the actual member
   cookie also test another Org, removed membership, absent/repeated actor,
   the older marker, and ordinary/legacy attempts; each must fail without
   producing a successful native attempt or using the ordinary proxy.
5. Build the pinned UI twice from its frozen dependencies, with the
   workbench enabled and `ENABLE_OSS_ORGANIZATION_PROTECTED_PLAYGROUND`
   enabled versus default. In isolated Chromium use a real form login,
   select A and the protected entry, and send a single text input.
   Require the matching marked response, actual CPU output and no ordinary
   inference call. Swap to the other actor using the same browser context;
   the remaining old view must not silently resend with a new actor or keep
   the old reply visible. Try scope changes, a late completion, quota 429,
   default-off and unsupported ingress/protocol in the separate browser
   regression fixture; do not count synthetic responses as model execution.
6. Immediately inspect the private PostgreSQL database. There must be one
   native detail, one reservation, one accepted attempt binding, and one
   projection for the successful Chromium request; upstream response ID,
   consumer Org and input/output total must agree. A denied attempt must not
   add a row. Destroy the isolated server, Worker connection, PostgreSQL,
   socket and credential state; independently confirm resources are gone.

`native-review-1` was independently verified with the earlier trusted CPU
fixture: 15 focused tests passed, one model completion (15 input + 5 output
tokens), one native consumer usage row and one attempt/binding, with
wrong scope, missing scope, duplicate scope, removal of membership, withdrawal
of policy and ordinary alias requests denied. Evidence SHA-256:
`c9de1f67264690a4dadcb8cfd907526669fc6400d08645a482a22e2da2f3f29f`.
That earlier result did not assert expected-actor matching or a Chromium UI.

## Exact v2 + UI joint observation: launch not approved

The pinned candidates passed 19 frozen backend tests, 136 scoped UI tests,
five locale checks, both production builds and eight Chromium cases against
synthetic HTTP. In the isolated real Server and PostgreSQL fixture, two
genuine A credentials could each read the enrolled, connected CPU model when
using their own expected actor. Wrong actor with another authorized A cookie,
missing/duplicate actor, wrong Org, and old contract got 403. A real Chromium
session signed in and selected the expected model and submitted to the
dedicated route. The Worker responded **503: Worker preparation unavailable**
from its actual private preparation endpoint. Chromium did not get a
completion; the corresponding real PostgreSQL single-receipt assertion,
post-completion warm-cookie UI checks and shipping gate remain unverified.
The denial is from the Worker preparation stage before native
quota reservation/dispatch in the execution coordinator.

The public error intentionally does not expose which Worker preparation
requirement failed. The logs show CPU model loading, not success of the
actual prepare render/tokenize calls. The seven executor, transport, Worker
preparation and fence files are byte-identical between the passing
native-review-1 and reviewed native-review-2 candidates. The earlier HTTP
case asked for 5 output tokens; the Chromium case set a bounded 64-token
maximum and had different timing. These are comparison variables, not a
root cause. The adjacent offline check runs the exact preparation method
against fixed observations and shows 5 and 64 both reach the same
template/tokenize inputs and valid claim with the earlier 15 input tokens.
It deliberately does not replace the real Worker: no real launch or engine
is tested by that check. Run it from the exact backend tree with:

```sh
python verification/org-terminal/protected-playground/offline_prepare_ab.py
```

Next isolated experiment: use a single fresh well-budgeted fixture with
short operator window, known approved artifacts and the same login,
model launch/generation, route, bridge and input. Instrument the Worker
internally with coarse reason/phase enumerations only: launch before
render, render result status/type, tokenizer result status/size, context
bound, launch recheck, one-time claim. Do not log prompts, bearer/cookie
values, raw payloads, URLs or credentials. Compare 5-token and 64-token
requests over the same private ingress at matched readiness, then compare
native HTTP and Chromium with identical payload and actor/scope. If a
control succeeds and another fails, retain the exact causal stage and
confirm PostgreSQL has only the expected successful rows. Do not reduce
the UI's tested requirement or publish the feature to avoid a refusal.

Sanitized joint observation SHA-256:
`3508476cccdc2e1d3572648dadabffccc7cbe7be9cd2d3340056284f08b68013`.
Offline method check SHA-256:
`36a1c34ed32ba4c7751e2ae946db5cb9cc6e786bca9e92f5da87e3f9e230d62b`.
Independent teardown SHA-256:
`34ff81055b6c51730180e70ae2255d78f88315e2081f7c4f733ce156823c2451`.
The isolated process, local socket, PG and temporary credential state were
removed. Neither the normal Server startup nor production flags changed.
