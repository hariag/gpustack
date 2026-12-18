# Review-only Higress usage wheel

The portable build, runtime, PyPI metadata, `uv.lock`, chart, and published
artifacts remain unchanged by default. The Dockerfile provides a separate
opt-in fork review mode. It derives a private local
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
`1.5.3-hariag.1` to avoid aliasing the old trial; the isolated source-level 227 runtime accepted exactly that URL and digest.
The OCI acceptance is separate. The initial discovery
wheel hash is retained only as provenance, not for installing this wheel.

The dedicated ephemeral validation workflow stages only pinned public inputs
and installs the derived wheel solely under its temporary runner directory.
It has no publisher, no secrets, and no connection to a production
environment. For exact 227 acceptance only, it can upload the wheel and its
verification manifest as a one-day Actions artifact; never pin production to
that expiring artifact.

## Local OCI candidate, never push or publish

Use the verified wheel from a fresh derivation staged at
`pack/.hariag-higress-wheel/`; the binary is intentionally gitignored and
never copied into the image filesystem. The reviewer controls the build
context. Build on a disposable Docker host with the normal GPUStack build
dependencies and network access to its usual public dependencies:

```sh
docker build --platform linux/amd64 --target gpustack --tag gpustack-review:local \
  --build-arg GPUSTACK_HARIAG_HIGRESS_REVIEW=true -f pack/Dockerfile .
docker run --rm --network none --entrypoint cat gpustack-review:local \
  /usr/share/gpustack/hariag-higress-review.json
```

The disabled-by-default option first uses the normal stock install, verifies
the portable inputs and exact database-readiness source/rootfs, then replaces
only the plugin distribution from the pinned local wheel with no index or
dependency resolution. It verifies installed metadata and manifest/module
hashes and runs dependency consistency checks. OCI fixture CI runs the same
offline installer and S6 helper inside a local Docker image, but does not
build the full accelerator image, run live Envoy or publish a tag. No
artifact download is required for any reproducible build.

## Required before shipping

- Build the full OCI candidate on a disposable host and record its image ID
  and receipt; record an unmodified stock build as a negative control. Review
  scripts never set `release_ready`, even after the local fixture succeeds.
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
