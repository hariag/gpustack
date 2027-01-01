# G5: Authenticated local Worker tunnel and audit detail

This remains a review-only, default-disabled pilot. No public predictor route, migration,
billing, fallback worker selection, or unrelated backend behavior changes.

The stock management API signs an actual Worker credential while running an isolated
TokenFlash app backed by PostgreSQL. The stock `/connect` WebSocket and stock
`MessageClient` bind the credential to its UUID. The candidate captures the local
manager object and registration generation under the stock per-client lock. CIDR-only
lookup, peer managers and direct dialing are ineligible. Requests on an already replaced
connection are refused rather than sent to a different connection.

The isolated verifier performs a real CPU Qwen chat over the tunnel, then runs G4's
projection against the same observed response. It checks wrong UUID/worker identity, an
inactive pilot mode, reconnect generation, a forced rolled-back detail insert, one committed
detail and four idempotent replays, and the stock authenticated native usage reader.
The final answer is **not** a normal public server /v1 request. In this stage, the
engine placement and orchestration of admission remain fixture code; the loopback Worker
client dials the real engine port directly rather than the stock Worker inference proxy.
The app does not invoke this pilot. G4's WAL restart was separately verified and is not
part of G5.

## Run on an isolated test host

Provide the exact candidate source, an offline dependency venv with PostgreSQL 17 and
TokenFlash dependencies, a CPU-only llama-server and a local compatible Qwen GGUF.
Prepare the three overlays and G4 adapter sources as demonstrated by baseline.sh; the
Docker wrapper used the existing isolated image, network none, cap-drop ALL, two CPUs,
read-only mounts for dependencies/engine/model, and one disposable writable state
directory. Scripts expect private loopback PostgreSQL at 55432 and app 55659, a fresh DB,
and disposable local credentials. Never run these scripts against a live installation.

Next: route through the Worker management listener and its existing
`X-TokenFlash-Model-Instance` dispatch resolved by the Worker, proving the exact engine
instance still owns the prepared request on the same tunnel. Correlate the single bound
engine response/receipt internally before enabling an explicitly approved normal /v1
pilot; stale/unsupported routes must fail closed.

## Exact local evidence

The independently reproduced test returned HTTP 200 with 22 prompt and 3 completion
tokens (25 total, 54 reserved). Exactly one native detail committed; four concurrent
replays did not duplicate it. An authenticated replacement moved the Worker connection
from generation 1 to 2 and the stale manager was rejected. Scoped native audit confirmed
exactly one row for the consumer Owner, no producer row, no cross-organization or member
access, and continued Owner access after member revocation.

Verification log SHA-256: `080fbf43bc32b84cb0c208396b48506f04fecd7090ac2deda5476439e493258b`.
PostgreSQL log SHA-256: `d5bd0e059d52385323dafced7a595468db5dd8cea585214b4c8eaff89ba4acac`.
CPU engine log SHA-256: `b51481d14aeef497b8e616e09897638a646b6f05b87619bdcaf14415ea072e44`.
