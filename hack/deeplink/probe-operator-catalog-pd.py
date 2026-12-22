"""Production preview algorithm with typed local operator/Worker fixtures."""

import json
from types import SimpleNamespace

from gpustack.schemas.models import ModelCreate
from gpustack.schemas.pd_mode_resolution import PDImageArtifact
from gpustack.schemas.workers import PD_FROZEN_BACKEND_FAMILY
from gpustack.scheduler.pd_artifact_platform import worker_for_bound_engine
from gpustack.server.pd.mode_resolver import resolve_pd_deployment
from gpustack.server.pd.operator_catalog import append_private_role_row, parse_operator_policy
from gpustack.server.pd.operator_engine_facts import (
    AuthorizedScope, OperatorEngineFacts, WORKER_CAPABILITY, worker_claim,
)


def digest(character):
    return "sha256:" + character * 64


repo = "registry.example.invalid/isolated-approved-image"
image = repo + "@" + digest("a")
draft = ModelCreate(
    name="operator-engine-preview", source="local_path", local_path="/models/qwen",
    cluster_id=23, backend="vLLM", image_name=image, enable_model_route=False,
    roles=[{"name":"prefill","replicas":2},{"name":"decode"},{"name":"router","backend_version":"0.1.17"}],
    disaggregation={"topology":"pd","mode":"vllm-nixl"},
)
scope = AuthorizedScope(22, 23)
actions = ("prefill", "decode")
raw = {
    "schema_version": 1,
    "engines": [
        {"scope":{"principal_id":22,"cluster_id":23}, "role":role,
         "repository":repo, "manifest_digest":digest("a"), "config_digest":digest("b"),
         "probe_receipt_digest":digest("c"), "engine_version":"0.33.0",
         "cuda_runtime_version":"13.0", "platform":"linux/amd64", "valid_until":90,
         "dependencies":{"vllm":"0.33.0","nixl":"1.5.0"}}
        for role in actions
    ],
}
policy = parse_operator_policy(json.dumps(raw).encode())
kernel = SimpleNamespace(name="Linux", architecture="x86_64")
worker = SimpleNamespace(
    cluster_id=23, owner_principal_id=22,
    status=SimpleNamespace(
        kernel=kernel, gpu_devices=[SimpleNamespace(type="cuda", vendor="NVIDIA")],
        pd_execution_features=[WORKER_CAPABILITY, PD_FROZEN_BACKEND_FAMILY],
    ),
)


def resolve(registry, proposed=draft, expected_scope=scope, now=10, selected=worker):
    runners = {}
    matched = []
    for role in proposed.roles:
        runners[role.name], fact = append_private_role_row(
            [], registry, expected_scope, proposed, role, [selected], now=now,
        )
        if fact:
            matched.append(fact)
    resolution = resolve_pd_deployment(
        proposed, {"nvidia"}, {}, runners, router_platform="linux/amd64",
        router_platforms={"linux/amd64"}, _compute_available_features=False,
        _populate_previews=False,
    )
    return matched, resolution


baseline, ordinary = resolve(OperatorEngineFacts())
assert not baseline
assert not resolve(policy)[0]  # A generic Worker marker cannot opt into arbitrary artifacts.
facts = [policy.lookup(scope, role, image, "linux/amd64", now=10) for role in actions]
assert facts[0].approval_digest != facts[1].approval_digest
features = worker.status.pd_execution_features
features.append(worker_claim(facts[0].approval_digest))
assert [match.role for match in resolve(policy)[0]] == ["prefill"]
features.append(worker_claim(facts[1].approval_digest))
matches, ok = resolve(policy)
assert len(matches) == 2 and ok.plan is not None, [x.code for x in ok.reasons]
for role in actions:
    resolved = ok.plan.roles[role]
    assert resolved.backend_version == "0.33.0"
    assert resolved.artifact.manifest_digest == digest("a")
    assert resolved.artifact.operator_config_digest == digest("b")
    assert resolved.artifact.dependencies["nixl"] == "1.5.0"
    assert resolved.artifact.operator_approval_digest in {fact.approval_digest for fact in facts}
    assert worker_for_bound_engine(worker, resolved, now=10) is worker
    assert worker_for_bound_engine(worker, resolved, now=90) is None
assert not any(r.code in {"version_unconfirmed","connector_dependency_unconfirmed"}
               and r.role in actions for r in ok.reasons)

for scope_, image_, now_ in (
    (AuthorizedScope(99, 23), image, 10),
    (AuthorizedScope(22, 99), image, 10),
    (scope, image.replace(digest("a"), digest("d")), 10),
    (scope, repo + ":mutable", 10),
    (scope, image, 90),
):
    rejected, result = resolve(policy, draft.model_copy(update={"image_name":image_}),
                               scope_, now_)
    assert not rejected
    if result.plan:
        assert all(not result.plan.roles[role].artifact.operator_receipt_digest for role in actions)

for override in ({"env":{"PYTHONPATH":"/unexpected"}}, {"run_command":"other-entrypoint"}):
    assert not resolve(policy, draft.model_copy(update=override))[0]

# A live Worker can withdraw one exact role without keeping authorization through its marker.
features.remove(worker_claim(facts[1].approval_digest))
assert worker_for_bound_engine(worker, ok.plan.roles["prefill"], now=10) is worker
assert worker_for_bound_engine(worker, ok.plan.roles["decode"], now=10) is None
assert [match.role for match in resolve(policy)[0]] == ["prefill"]

# HTTP degrees of freedom don't grant evidence, and markerless Workers cannot be added.
worker.status.pd_execution_features.remove(WORKER_CAPABILITY)
assert not resolve(policy)[0]
assert all(worker_for_bound_engine(worker, ok.plan.roles[role]) is None for role in actions)

ordinary_artifact = PDImageArtifact(image_name=image).model_dump()
assert "operator_receipt_digest" not in ordinary_artifact
assert "operator_config_digest" not in ordinary_artifact
assert "operator_approval_digest" not in ordinary_artifact
assert "operator_valid_until" not in ordinary_artifact
for bad in (b'{"schema_version":1,"schema_version":1,"engines":[]}',
            b'{"schema_version":1,"engines":[],"public_override":true}'):
    try:
        parse_operator_policy(bad)
    except ValueError:
        pass
    else:
        raise AssertionError("malformed private policy was accepted")
print("NATIVE_PD_PREVIEW_OPERATOR_ALLOW_DENY_FIXTURE; OFFICIAL CATALOG AND NEW WORKER GATE")
