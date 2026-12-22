# Protected CPU preparation: initial launch evidence refusal

Exact backend `06fb1b1c915a73c1f7cfceea0d2f3a70d24d4ee3`. The full
frozen diagnostic/API test set passed 36/36. On the isolated actual CPU
cell, one authenticated Member selected the authorized and currently
tunnel-connected route; the first controlled **HTTP** request asked for
five output tokens and returned 503. The Worker produced:

```text
workspace_prepare_rejected stage=launch_before reason=launch upstream_status=None
```

This was **before** engine template/tokenize requests, the token limit
check, quota reserve, or inference dispatch. The 64-token and Chromium
comparisons were not run after this first failure. An earlier native-v1
five-token fixture had completed inference, but five tokens now reproduce
the failure with no browser in the path. The engine reported model
loading and listening at startup; that is not proof of its listener at
the attempted prepare. No success or accounting reconciliation is
claimed for this run.

## Narrow boundary and deterministic offline control

Worker authentication, endpoint lookup for the exact model/instance
and worker, and agreement of the prepared frame with the enrolled
model/instance/worker/restart tuple precede `launch_before`. An exception
from the observer would have been classified `reason=io`; the observed
`reason=launch` means it returned no launch. The actual local gate can
return this in two ways: the strictly local endpoint fence denied the
tuple/launch type, or the isolated observer found no live process owning
the enrolled TCP listener.

The success and refusal probes both reuse the same stock acceptance
template's launch and observer block. The recorded block gives the gate
the endpoint and expected tuple from the same selected placement,
with matching non-null restart count, no DP rank or component, and an
enabled fence. Those reconstructed inputs pass the exact fence offline;
this limits hypotheses, but is not a retained snapshot of the historical
failed prepare. In the original refusal the observer did not log
process-alive or listener-owned separately. Do not conclude model crash,
permission error, or wrong port from the generic stage.

Run from this backend tree with Python/psutil:

```sh
D=verification/org-terminal/protected-launch-observation
python "$D/offline_launch_fence.py" "$D/recorded-fixture-observer.txt"
```

The offline control uses the exact fence and test observer with a new
loopback subprocess. A matching authorized process/listener returns a
launch token; wrong component/rank/restart fail the fence; a live process
which closes its listener still passes structural identity yet returns no
launch, as does an exited process. This reproduces the ambiguity of the
failure class without a GPU, model, Worker, or Server runtime.

## Next one-shot observation

Only with a fresh mutually exclusive approved isolated CPU fixture:
record bounded internal enums or booleans for structural fence result,
matching generation before/after, process-live result, same process start
time, and whether a listener belongs to the expected PID at the bound port.
Keep startup health verification separate. Use the same endpoint,
authenticated actor, and five-token body; abort at the first failing gate.
Do not fall back to a generic TCP connect or a startup-only health result
when current process ownership is unavailable. Do not waive generation
matching. If the first call proceeds, use independent request identities
for a same-cap browser comparison. A later failure warrants a narrow fix at
the measured boundary only. A normal Worker runtime observer uses actual
manager/Docker launch identity; the disposable CPU fixture's PID/socket
observer does not establish that deployed runtime path.

The isolated container, PG, process and synthetic state were removed;
no browser bridge started. Evidence digests: actual
`5c8b41012b7b923773741a035118644b41de73c92e33f7228823d5af5a2189d3`,
offline `99b2fe854a3a3e34093568b16d46e5a6f6f42fb17611b21db1364d93f5259e87`,
cleanup `b545784de1267c72061a0bf94e512357ef007c67db6cd0d8605a520cab057678`.

## Opt-in observation candidate

The separate launch-telemetry review adds a trusted constructor option
`WorkspaceProtectedProxy(..., trace_launch=True)`, off by default and
not a production or ingress setting. The fence still evaluates the
same predicate once, and the same observer decides its launch result.
The scoped trace is reset even when the observer raises or is cancelled.

For a later approved disposable fixture, capture a diagnostic-only
process birth anchor with `try_fixture_start_time(proc)` after the
existing startup-health check. Use `observe_fixture_launch(...)` from
the adjacent helper in place of the recorded observer for that fixture
only, passing the same expected target, process, port and failure
control. Keep all earlier Worker authorization intact. This helper
does not replace the normal manager/Docker launch observer. It neither
substitutes a TCP-connect check nor uses the birth anchor to change the
old predicate or return token.

The private Worker log emits only the trusted attempt UUID and bounded
markers: fence pass, endpoint epoch match, tuple match, process alive,
same observed start time, and listener belongs to the expected PID.
Process fields are recorded as unknown if not observed; no PID, port,
paths, URLs, exceptions, credentials, prompt or payload are added.
Clients still receive the same generic fail-closed 503.

Run `python -m pytest -q tests/worker/test_workspace_launch_observation.py`
under the frozen project dependencies. A local WSL source-extracted run
executed both tests using the exact fence/observation methods and a real
loopback child process: matching listener, mismatch in epoch/tuple,
listener loss while the process remained alive, process exit, and a
non-authorizing diagnostic birth mismatch. It also proved default-off
logging and no correlation leak after an observer exception. This run did
not start the GPUStack HTTP/PG stack or any setup on the shared server.
Output SHA-256:
`9936a1e29fa4b3eb5660c85ba709ea42bcd945039789cc22ad0409c79a8008b8`.

## Single actual CPU sample with private launch telemetry

Exact backend `5bd8941618bc866e8b0628a41a6e7be96d49ea8d`. One bounded
isolated fixture ran the existing native Server, PostgreSQL, authenticated
Worker reverse tunnel and real CPU model components. The same synthetic
Member signed in normally, selected the exact ready protected route, and
submitted one **standard HTTP 5-token** request with the expected actor
and organization. Its result was HTTP 200. For the same server-generated
attempt, both before and after preparation reported fence pass, epoch
match, tuple match, process alive, same process birth and listener owned.
The private PostgreSQL audit found exactly one native detail for the
correct consumer plus the expected single attempt and binding; no negative
inference requests were sent in this window.

This successful sample did not reproduce the earlier, independently
recorded 503. It does not identify or fix the historical cause, validate
64-token or Chromium completion, or establish the ordinary Worker startup
and production gateway path. Keep the existing fence and observation
requirements. No code correction is warranted without a captured failing
branch; if a later explicitly approved failure records an observed
structural versus listener distinction, use that specific boundary for a
narrow fix, not an arbitrary wait, retry or weaker health probe.

The only private container, test PostgreSQL and synthetic state were
removed, no browser socket opened, no model or image was copied, and the
read-only baseline was unchanged. Starting/final capacity was
4906/7800 MiB (root/data); one measured running low was 4859/7800 MiB.
Sanitized evidence digest: `f2c03654170c57b0066ae5fc4d540aa820ce0f9801ba1708d49dc6aece8d8251`.
Cleanup digest:
`928689191df328feeabb6a6e1cc6200cb831a36288255f910beb34795c004bb7`.

## Later browser-only 5-token comparison (plan, not run)

Keep the exact Worker/Server candidate and fixture enrollment contract.
Serve the already built login UI and a narrowly allowed same-origin
private API bridge from an operator-local loopback browser host. Under a
genuine form login as the same synthetic Member, verify the eligible route
and send one **native Chromium fetch** of the protected chat with an
explicit 5-token bound, actor and organization, no redirects and no
retries. This is a browser networking and authentication comparison, not
validation of the review UI's normal fixed 64-token Send action. Do not
rewrite the normal UI POST in transit or claim 64-token UI release evidence.

Keep Chrome, bundles and proof runner off the shared CPU host. Budget at
least 100 MiB of transient root-volume headroom for the same small isolated
Server/PG/Worker fixture and private owner-only bridge; the earlier single
sample had a 47 MiB observed root-volume drop, not a measured peak.
Run only with exclusive use, start at least 4800/7500 MiB root/data, and
hard-stop at 4400/7500 MiB or any unexpected scope change. Reuse pinned
local image/model assets. Do not request a GPU, publish a socket, or
download new dependencies.

Before deleting synthetic state, retain only numeric HTTP input/output
counts and numerical PostgreSQL totals, their consistency and row counts,
HTTP status, and sanitized launch-trace markers. Never retain raw request
or response content, cookie, credentials, or topology. In the single HTTP
sample above, only positive input and output in 1..5 plus HTTP-to-PG total
equality were retained; the numeric split and total are not recoverable
from the cleaned fixture, and another experiment's values must not be
substituted. Stop after the single planned browser submission whatever
the result; only report a cause if the corresponding failing stage is
actually observed.

## Completed Chromium 5-token browser-network comparison

Exact backend `5bd8941618bc866e8b0628a41a6e7be96d49ea8d` and paired UI
`hariag/gpustack-ui@ca336d6a7fd5b8fe563919ac7e1a50cefd3d274f`. A real
Chromium session used the regular login form as the fixture Member,
selected the authorized organization, and became eligible in the
native protected catalog. A same-origin browser-native fetch then sent
exactly one explicitly bounded **5-token** CPU request to the protected
chat route. It returned HTTP 200 and a real model result. The frozen
UI's normal fixed **64-token** Send action was not activated; the
browser bridge did not rewrite the request.

HTTP recorded **15 input, 5 output, 20 total tokens**. The isolated
PostgreSQL audit matched the consumer, upstream response ID and the
input/output/total individually. Exactly one native detail, reservation,
projection marker and attempt binding existed. Both Worker launch
observations correlated to the same verified server-generated attempt
and showed fence pass, matching epoch and tuple, live process, same birth
and ownership of the listener. The sanitized observation replaces the
actual attempt UUID with one alias only after verifying all four lines
had the same UUID.

No 64-token action, second inference request or retry was performed.
These results verify this one browser-network control, not the product
button, ordinary Worker startup, a production gateway or the cause of
the historical 503. No deployment flag, security predicate, or production
configuration was changed.

Source-linked capture SHA-256:
`4d73b68d68b706fb6ed551a9046902c688be49cb7e13d66f567d2651211af74e`.
Teardown SHA-256:
`3fe6bbc695936865c728c65792c21537686052a39292b9a647c64a5bfa7e210a`.
The private container, PG, Unix bridge and temporary synthetic contents
were independently removed, including local transient credentials/result.
Free bytes root/data: start **5143912448/8178446336**, running observed
**5095981056/8178241536**, final **5143846912/8178446336**. The running
sample is an observed reading, not an upper bound on peak usage.
