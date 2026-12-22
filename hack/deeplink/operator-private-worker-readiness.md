# Worker private readiness and authenticated proxy

After protected runtime publication, the same Worker owner rechecks the
fresh bound role/actor/epoch and approved local Docker container, including
image ID, running state, exclusive owned internal bridge, actual endpoint
ID on both Docker readbacks and IPAM. A client cannot supply this address.
Ordinary managed-rank readiness uses this socket for fixed `GET /health`
without environment proxies or redirects. Existing Worker proxy
authentication and registered endpoint selection remain in place. A protected
target additionally requires the live Worker credential; its enrollment
credential does not grant data-plane access. Worker-only credentials and
cookies are removed before forwarding; absent/stale protected endpoints do
not fall back to a host port. No new web route is opened.

Exact package tests in strict runc with no GPU, DRI, KFD or RDMA devices:
1,186 passed, 11 skipped. This includes real loopback HTTP through the actual
FastAPI Worker proxy/auth path with an isolated endpoint authority fixture;
unauthenticated request 401, enrollment-only 403, live Worker request
observes CPU response, unavailable authority 503 without host fallback.
Existing normal Worker proxy, streaming, disconnect and managed lifecycle
tests also passed. Exact internal IPAM and stale/mismatched-container tests
are application tests, not GPU observations.

Separate real standard Server/PG/Worker smoke used the candidate source,
a real organization and authenticated Worker registration. All three
runtime containers had no devices, no host socket, no published
ports and no privilege. Server reported the normal Worker Ready; its HTTP
health endpoint returned 200 only after startup readiness settled. The
unauthenticated Worker proxy returned 401. Its ordinary enrollment
credential could reach the stock handler, which returned 400 for a missing
destination. A small real CPU HTTP listener in the same owned internal
network returned the expected body to the Server test client. No
protected capability, model, assigned role, or Gateway inference was
created. Both Server/PG, Worker, CPU peer and network were reclaimed.
The CPU listener did not stand in for a GPU model or a protected authorization.

For replay, place a source-only `full.tar` (`git archive REVISION gpustack`)
next to the wrapper and its Python probe in a disposable local folder.
Pass the pre-existing frozen virtualenv, reviewed GPUStack wheel directory,
registered Worker tools, and exact Runner wheel file to
`reproduce-private-worker-readiness.sh`. The runner uses existing cached
CPU images only, enforces root capacity guards, and does not publish ports.

Still required before enablement: a genuinely authorized protected
Scheduler group and healthy role endpoints reached by the actual Router/
GPUStack gateway, true GPU runtime exact-device readback, and restart
recovery. Actual LMCache owner capability is unchanged and disabled.
