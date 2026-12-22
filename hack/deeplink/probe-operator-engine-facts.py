"""CPU-only contract: no official catalog claims and no Docker access."""

from dataclasses import replace

from gpustack.server.pd.operator_engine_facts import AuthorizedScope, EngineFacts, OperatorEngineFacts

scope = AuthorizedScope(11, 12)
def sha(letter):
    return "sha256:" + letter * 64

fact = EngineFacts(
    scope, "prefill", "registry.example.invalid/engine", sha("a"), sha("b"),
    "linux/amd64", "0.33.0", (("vllm", "0.33.0"), ("nixl", "1.5.0")), sha("c"), 100,
)
key = fact.identity
assert OperatorEngineFacts([fact]).lookup(*key, now=10) is None
active = OperatorEngineFacts([fact], enabled=True)
assert active.lookup(*key, now=99) is fact
for attempt in (
    (AuthorizedScope(21, 12), *key[1:]),
    (AuthorizedScope(11, 22), *key[1:]),
    (scope, "decode", *key[2:]),
    (scope, "prefill", fact.repository + ":latest", key[-1]),
    (scope, "prefill", fact.repository + "@" + sha("d"), key[-1]),
    (*key[:-1], "linux/arm64"),
):
    assert active.lookup(*attempt, now=10) is None
assert active.lookup(*key, now=100) is None
fact.assert_runtime_image(manifest_digest=sha("a"), config_digest=sha("b"))
try:
    fact.assert_runtime_image(manifest_digest=sha("a"), config_digest=sha("d"))
except ValueError:
    pass
else:
    raise AssertionError("unbound OCI configuration accepted")
for change in (
    {"dependencies": (("vllm", "0.33.0"),)},
    {"dependencies": (("vllm", "0.33.0"), ("nixl", "1.5.0"), ("nixl", "1.5.1"))},
    {"manifest_digest": "sha256:fake"},
):
    try:
        replace(fact, **change)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid authority was accepted")
try:
    OperatorEngineFacts([fact, fact], enabled=True)
except ValueError:
    pass
else:
    raise AssertionError("ambiguous receipt accepted")
assert replace(fact, valid_until=101) != fact
assert (OperatorEngineFacts([replace(fact, valid_until=101)], enabled=True).snapshot_digest()
        != active.snapshot_digest())
print("operator facts: fail closed by default; exact artifact, tenant, platform, role, lifetime and snapshot")
