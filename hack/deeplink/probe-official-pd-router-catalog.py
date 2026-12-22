"""Inspect the real GPUStack catalog selector using its locked official Runner."""

from importlib.metadata import version

from gpustack.schemas.role_images import embedded_role_images

assert version("gpustack-runner") == "0.1.34.post7"
catalog = embedded_role_images()
assert catalog is not None
digest = "sha256:cee5be1e3befa8784aa38ad1dfdfce5c121a9d067026d441988e25415404ba2e"
entry = catalog.select(
    "vLLM Router", version="0.1.17", platforms={"linux/amd64"},
    preferred_platform="linux/amd64",
)
assert entry is not None and entry.artifact().manifest_digest == digest
assert entry.program.entrypoint == ["/usr/local/bin/vllm-router"]
print("LOCKED_OFFICIAL_RUNNER_SELECTS_EXPECTED_VLLM_ROUTER_FOR_EXACT_AMD64")
try:
    catalog.select("vLLM Router", version="0.1.17",
                   platforms={"linux/amd64", "linux/arm64"})
except ValueError as error:
    assert "Multiple compatible" in str(error)
    print("DUAL_PLATFORM_WITHOUT_PREFERENCE_IS_AMBIGUOUS")
else:
    raise AssertionError("expected a platform ambiguity without preference")
