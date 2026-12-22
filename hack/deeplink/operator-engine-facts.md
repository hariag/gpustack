# Operator-owned evidence for independently built vLLM images

The ordinary Runner catalog stays first-class and unmodified. This experiment
introduces a separate immutable, default-off evidence lookup. It is not a
request schema and is not wired to the preview, scheduler or Worker. Direct
Python construction is only the test and future trusted Server installation
boundary. Expose no endpoint that lets a model author create or edit these facts.

## Measured source, operator approval, native use

1. Resolve the exact application manifest and configuration digests through
   an approved authenticated registry. Obtain actual OCI platform and verify
   the bytes in that platform; reject a tag, an index-only value, or an
   ambiguous platform. Never list or upload unrelated registry credentials.
2. In a new nonprivileged, no-network, no-accelerator container of that exact
   image, measure installed packages and expected entrypoints using a pinned
   reviewed collector. Save the actual probe output and artifact identifiers.
   The full upstream Runner catalog publication requires its real release
   pipeline and must not be recreated with made-up CI receipts.
3. A Server operator validates the policy and selects model-side role,
   tenant, cluster, exact repository+manifest/config/platform, versioned
   dependencies, receipt digest and expiration. Load it from a narrowly
   scoped read-only operator-controlled configuration, not from a catalog URL
   supplied by a model author or from a shared image tag. Independently verify
   that file/input authority in the installation layer; this sample has no
   loader. Scope, approval and expiry are never supplied by the client.
4. Pass only matching facts into the native resolution dependency evidence,
   with official Runner behavior preserved for all other inputs. Bind the
   exact evidence snapshot to the existing Server-signed preview/commit
   context. Revocation or mismatch requires a fresh ordinary preview and
   cannot be silently replaced by unknown or fabricated official evidence.
5. Worker admission must recheck tenant/role/epoch and actual image manifest
   and configuration, then apply the protected Docker startup policy and
   network checks. Package metadata only says what packages were found;
   real KV connector communication and model correctness remain separate
   actual inference gates.

The isolated CPU probe checks disabled behavior, scope/role/platform/image
mismatches, expiration, unsupported digest, missing or ambiguous NIXL data,
and exact runtime digest comparison. No live production authority is added.
