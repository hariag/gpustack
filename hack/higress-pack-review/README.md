# Review-only Higress usage wheel

This directory does not alter GPUStack's default build, runtime, PyPI metadata,
`uv.lock`, Dockerfile, chart, or published artifacts. It derives a private local
wheel under an explicit review command and never installs into a live serving
environment or publishes any output. The root dependency remains the official
`gpustack-higress-plugins==0.6.0`; its existing locked hash is the input, not the
corrected wheel's hash.

The lock pins original source commit **and** tree, vetted usage patch SHA-256,
official wheel URL and SHA-256, Go version and build flags, separate review build
identity `0.6.0+hariag.2`, and the Wasm hash actually observed in the earlier
Envoy/PostgreSQL trial. The official wheel supplies every unrelated plugin and
Python member. The changed module gets a new immutable URL, with the original
module still available at its original URL. The wheel's version, manifest, module
metadata and RECORD are regenerated; unrelated module bytes and base dependency
metadata stay unchanged. The archive uses sorted normalized entries, fixed
timestamps, stable modes, and no compression-codec variance. MD5 is included
only for the upstream metadata format, never as the trust check.

## Reproduce without publishing

Use Python 3.12, Go 1.24.4, a local Git repository with the exact commit/tree, the
lock-matching original wheel, and an isolated Go module cache. Stage the cache
using `GOWORK=off GOTOOLCHAIN=local GOMODCACHE=...`: from the untouched
source's `extensions/gpustack-token-usage`, run `CGO_ENABLED=0 go list
-mod=readonly -deps -test ./...` and `GOOS=wasip1 GOARCH=wasm CGO_ENABLED=0 go
list -mod=readonly -deps ./...`. These are the separate online cache-fill
steps. Warm the broader `go mod verify` graph with `go mod download all` in
one **separate disposable worktree** at the same source commit; accept only
added rows to that worktree's `extensions/gpustack-token-usage/go.sum`, never
use its edited source or sum during compilation. The upstream input checkout
remains pristine, and portable module verification and build are offline. Then:

```sh
python -m unittest discover -s hack/higress-pack-review -v
python hack/higress-pack-review/derive_wheel.py /staged/official.whl /tmp/review-wheel \
  --rebuild /staged/exact-official-git --offline-cache /staged/go-mod-cache
```

The derivation archives only the exact Git object, checks and applies the patch,
runs native Go tests with remote module/VCS/toolchain fallback disabled,
compiles twice from separate fresh paths and independent compiler caches, and
requires byte-identical Wasm and wheel. The run receipt records both hashes.
The normalized Go flags produced a different hash from the earlier live
trial. The selected Wasm is pinned by SHA-256 and receives unique module URL
`1.5.3-hariag.1` to avoid aliasing the old trial; a fresh isolated runtime
acceptance must use exactly that new URL and digest. The initial discovery
wheel hash is retained only as provenance, not for installing this wheel.

The dedicated ephemeral validation workflow stages only pinned public inputs
and installs the derived wheel solely under its temporary runner directory.
It has no publisher, no secrets, and no connection to a production
environment. For exact 227 acceptance only, it can upload the wheel and its
verification manifest as a one-day Actions artifact; never pin production to
that expiring artifact.

## Required before integration or shipping

- Obtain independent deterministic hashes, then pin the selected Wasm and wheel
  digests. The review script cannot set `release_ready`. If module bytes differ
  from the earlier trial, retain the previous run as historical evidence only.
- Integrate with an explicit, fork-only nondefault `pack` mode and a separate
  effective image dependency/content lock, not a mutation of official PyPI
  bytes or an expiring artifact. Provide the verified private local wheel to
  the final image dependency install and check the active distribution version,
  module hash and dependency consistency. Root `uv.lock` continues to describe
  the portable source/wheel path, which is not the corrected image. The
  standard version specifier `==0.6.0` includes a local build suffix; a resolver
  still needs the selected wheel as an explicit input.
- On 227 run the **actual resulting image** without a bind-mounted module.
  Verify Envoy's loaded 1.5.3-hariag.1 digest, paired browser/API, and request-ID joins
  to PostgreSQL for successful measured/zero usage, upstream 503, gateway
  local 503/reset, and SSE terminal failure. No phantom completions/tokens.
  Do not relabel a stock wheel/image build green as this check.
- Helm's default plugin server uses the same server image and tag, but mixed
  replica rollout and a dedicated plugin server are separate cases. Verify the
  exact versioned module bytes via the service before switching GPUStack.
  Stage the upgraded plugin server first with both versions available; then
  roll the controller/server and verify Envoy. Roll back in reverse order.
  An external or overridden plugin server must explicitly serve matching 1.5.3
  bytes or the fork profile is unsupported. Existing root HTTP readiness
  does not establish module availability. Preserve fail-closed behavior.
