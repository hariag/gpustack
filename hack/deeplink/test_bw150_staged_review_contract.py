"""The private staged host review must not widen native or public admission."""

import hashlib
import json
from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from gpustack.schemas.deeplink import DeepLinkStagedProfile
from gpustack.schemas.deeplink_local_launch import BW150LocalRuntimeArtifact
from gpustack.schemas.deeplink_staged_host import (
    BW150StagedRuntimeArtifact,
    DeepLinkBW150LocalStagedLab,
)
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from gpustack.server.pd.deeplink_review_policy import (
    get_bw150_staged_review_policy,
    load_bw150_review_policy,
    load_bw150_staged_review_policy,
)
from hack.deeplink.test_bw150_local_pd import fixtures


def staged_fixture(tmp_path):
    native, *_ = fixtures()
    profile = DeepLinkBW150LocalStagedLab.model_validate(
        native.model_dump()
        | {
            "profile": "deeplink-bw150-local-staged-lab",
            "transport": "dlslime-staged-host",
        }
    )
    digest = "sha256:" + hashlib.sha256(profile.model_dump_json().encode()).hexdigest()
    d = "sha256:" + "1" * 64
    generation = uuid4()
    data = {
        "artifact": {
            "transport": "dlslime-staged-host",
            "profile_digest": digest,
            "base_manifest": profile.prefill.image,
            "image_config_digest": d,
            "role_program_digest": d,
            "staged_plugin_manifest_digest": d,
            "sidecar_program_digest": d,
            "input_tree_digest": d,
            "model_tree_v1_digest": d,
        },
        "worker_id": 1,
        "worker_uuid": "fixture-worker",
        "worker_server_generation": str(generation),
        "prefill_minimum_vram_bytes": 1024,
        "decode_minimum_vram_bytes": 1024,
    }
    path = tmp_path / "staged.json"
    path.write_text(json.dumps([data]))
    path.chmod(0o600)
    scope = dict(
        worker_id=1, worker_uuid="fixture-worker", worker_server_generation=generation
    )
    return native, profile, data, path, scope


def test_private_contract_is_not_public_or_native(tmp_path):
    _, profile, data, path, scope = staged_fixture(tmp_path)
    # Parsing an immutable stored profile does not authorize a public deployment.
    assert (
        TypeAdapter(DeepLinkStagedProfile).validate_python(profile.model_dump())
        == profile
    )
    with pytest.raises(ValidationError):
        BW150LocalRuntimeArtifact.model_validate(data["artifact"])
    with pytest.raises(DeepLinkArtifactMismatch):
        load_bw150_review_policy(str(path), data["artifact"]["profile_digest"])
    policy = load_bw150_staged_review_policy(str(path), profile, **scope)
    assert policy.worker_id == 1
    assert policy.artifact.transport == "dlslime-staged-host"


@pytest.mark.parametrize(
    "mutation", ["native-abi", "missing-model-tree", "mutable-image", "bad-transport"]
)
def test_staged_artifact_rejects_ambiguous_or_unpinned_inputs(tmp_path, mutation):
    _, _, data, _, _ = staged_fixture(tmp_path)
    a = data["artifact"]
    if mutation == "native-abi":
        a["native_lmcache_digest"] = a["role_program_digest"]
    elif mutation == "missing-model-tree":
        a.pop("model_tree_v1_digest")
    elif mutation == "mutable-image":
        a["base_manifest"] = "repo/image:latest"
    elif mutation == "bad-transport":
        a["transport"] = "nixl-ucx-tcp-cpu"
    with pytest.raises(ValidationError):
        BW150StagedRuntimeArtifact.model_validate(a)


@pytest.mark.parametrize(
    "mutation",
    [
        "off",
        "duplicate",
        "unsafe-mode",
        "symlink",
        "oversize",
        "wrong-profile",
        "wrong-manifest",
        "wrong-worker",
        "worker-bool",
        "wrong-uuid",
        "wrong-generation",
        "bool-vram",
        "native-profile",
    ],
)
def test_staged_policy_rejects_invalid_scope(tmp_path, mutation):
    native, profile, data, path, scope = staged_fixture(tmp_path)
    candidate = str(path)
    if mutation == "off":
        candidate = None
    elif mutation == "duplicate":
        path.write_text(json.dumps([data, data]))
    elif mutation == "unsafe-mode":
        path.chmod(0o666)
    elif mutation == "symlink":
        link = tmp_path / "link"
        link.symlink_to(path)
        candidate = str(link)
    elif mutation == "oversize":
        path.write_bytes(b" " * ((1 << 20) + 1))
    elif mutation == "wrong-profile":
        data["artifact"]["profile_digest"] = "sha256:" + "f" * 64
        path.write_text(json.dumps([data]))
    elif mutation == "wrong-manifest":
        data["artifact"]["base_manifest"] = "repo/image@sha256:" + "f" * 64
        path.write_text(json.dumps([data]))
    elif mutation == "wrong-worker":
        scope["worker_id"] = 2
    elif mutation == "worker-bool":
        scope["worker_id"] = True
    elif mutation == "wrong-uuid":
        scope["worker_uuid"] = "another-worker"
    elif mutation == "wrong-generation":
        scope["worker_server_generation"] = uuid4()
    elif mutation == "bool-vram":
        data["prefill_minimum_vram_bytes"] = True
        path.write_text(json.dumps([data]))
    elif mutation == "native-profile":
        profile = native
    with pytest.raises(DeepLinkArtifactMismatch):
        load_bw150_staged_review_policy(candidate, profile, **scope)


def test_staged_policy_has_separate_opt_in(tmp_path, monkeypatch):
    _, profile, _, path, scope = staged_fixture(tmp_path)
    monkeypatch.setenv("GPUSTACK_DEEPLINK_BW150_REVIEW_POLICY_FILE", str(path))
    monkeypatch.delenv(
        "GPUSTACK_DEEPLINK_BW150_STAGED_REVIEW_POLICY_FILE", raising=False
    )
    with pytest.raises(DeepLinkArtifactMismatch, match="disabled"):
        get_bw150_staged_review_policy(profile, **scope)
    monkeypatch.setenv("GPUSTACK_DEEPLINK_BW150_STAGED_REVIEW_POLICY_FILE", str(path))
    assert get_bw150_staged_review_policy(profile, **scope).worker_id == 1
