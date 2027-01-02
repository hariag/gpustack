"""BW150 compatibility review, not public deployment admission."""

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from gpustack.api.exceptions import BadRequestException
from gpustack.schemas.deeplink import DeepLinkBW150To6000D
from gpustack.schemas.models import ModelCreate
from gpustack.schemas.pd_mode_resolution import PDDeploymentResolveRequest
from gpustack.server.pd.mode_resolver import (
    resolve_pd_deployment,
    resolution_can_commit,
)
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    RoleRuntimeArtifact,
    RoleArtifactObservation,
    ReviewedRoleArtifact,
    profile_digest,
    review_role_artifacts,
)
from gpustack.validation.pd import validate_pd_config
from hack.deeplink.test_heterogeneous_contract import _model

NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)


def digest(x):
    return "sha256:" + x * 64


def spec():
    m = _model()
    m["name"] = "review-bw150-6000d"
    p = m["disaggregation"]["deeplink_staged_profile"]
    p["profile"] = "deeplink-bw150-to-6000d"
    p["prefill"].update(
        vendor="hygon",
        accelerator="BW150",
        runtime="dcu",
        vllm_version="0.33.0",
        image="review.invalid/bw@" + digest("5"),
    )
    p["decode"].update(vllm_version="0.33.0", image="review.invalid/nv@" + digest("6"))
    for role in ("prefill", "decode"):
        p[role]["kv"].update(attention_backend="TRITON_ATTN", kv_layout="LBNHC")
    return m


def fixture():
    p = DeepLinkBW150To6000D.model_validate(
        spec()["disaggregation"]["deeplink_staged_profile"]
    )
    rev = []
    facts = []
    for i, role in enumerate(("prefill", "decode"), 1):
        e = getattr(p, role)
        runtime = RoleRuntimeArtifact(
            platform="linux/amd64",
            base_manifest=e.image,
            launch_manifest=e.image,
            overlay_digest=digest("a"),
            mapped_libraries_digest=digest("b"),
            hma_enabled=False,
        )
        rr = ReviewedRoleArtifact(
            profile_digest=profile_digest(p), flavor="plain", role=role, runtime=runtime
        )
        ob = RoleArtifactObservation(
            **rr.model_dump(),
            worker_id=i,
            worker_generation=5,
            vendor=e.vendor,
            accelerator=e.accelerator,
            hardware_runtime=e.runtime,
            compatibility_digest=digest("c"),
            measured_at=NOW,
        )
        rev.append(rr)
        facts.append(ob)
    return p, rev, facts


@pytest.mark.parametrize(
    "path,value",
    [
        (("prefill", "vendor"), "metax"),
        (("prefill", "accelerator"), "C500"),
        (("prefill", "runtime"), "maca"),
        (("decode", "vllm_version"), "0.30.0"),
        (("prefill", "image"), "review.invalid/bw:latest"),
        (("decode", "image"), digest("6")),
        (("decode", "kv", "attention_backend"), "FLASH_ATTN"),
        (("prefill", "kv", "kv_layout"), "LBHNC"),
        (("decode", "kv", "weights_digest"), digest("f")),
        (("decode", "kv", "tokenizer_digest"), digest("f")),
        (("prefill", "kv", "block_size"), 32),
        (("transport",), "dlslime-rdma"),
        (("attestation",), {"verified": True}),
    ],
)
def test_bw_identity_never_relabels(path, value):
    m = spec()
    obj = m["disaggregation"]["deeplink_staged_profile"]
    for k in path[:-1]:
        obj = obj[k]
    obj[path[-1]] = value
    with pytest.raises(ValidationError):
        ModelCreate.model_validate(m)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options",
    [
        {},
        {"plan_verified": True},
        {"for_evaluation": True},
        {"skip_runtime_availability": True},
    ],
)
async def test_bw_native_model_write_stays_closed(options):
    m = ModelCreate.model_validate(dict(spec(), replicas=0))
    with pytest.raises(BadRequestException) as e:
        await validate_pd_config(None, m, **options)
    assert "BW150-to-6000D" in e.value.message


def test_bw_draft_preview_reports_exact_profile_not_homogeneous():
    req = PDDeploymentResolveRequest.model_validate({"deployment": spec()})
    r = resolve_pd_deployment(req.deployment, {"hygon", "nvidia"}, {}, {})
    assert r.status == "mismatch" and not resolution_can_commit(r)
    assert r.plan is None and r.preview_token is None
    assert r.reasons[0].code == "deeplink_staged_unverified"
    assert "BW150" in r.reasons[0].message


def test_artifact_review_bw_only_plain_and_both_corrections():
    p, rev, facts = fixture()
    with pytest.raises(DeepLinkArtifactMismatch):
        review_role_artifacts(p, "plain", now=NOW)
    result = review_role_artifacts(
        p,
        "plain",
        allowlist=rev,
        observations=facts,
        current_generations={1: 5, 2: 5},
        now=NOW,
    )
    assert result["prefill"].artifact.pull_reference == p.prefill.image
    assert result["decode"].artifact.pull_reference == p.decode.image
    with pytest.raises(DeepLinkArtifactMismatch, match="remain unverified"):
        review_role_artifacts(p, "lmcache-composed", now=NOW)
    # Fixture-only inputs are not actual worker observations or published images.
    for i in (0, 1):
        newrev = list(rev)
        newfacts = list(facts)
        rt = rev[i].runtime.model_copy(update={"overlay_digest": None})
        newrev[i] = rev[i].model_copy(update={"runtime": rt})
        newfacts[i] = facts[i].model_copy(update={"runtime": rt})
        with pytest.raises(DeepLinkArtifactMismatch, match="stock image"):
            review_role_artifacts(
                p,
                "plain",
                allowlist=newrev,
                observations=newfacts,
                current_generations={1: 5, 2: 5},
                now=NOW,
            )


@pytest.mark.parametrize(
    "change",
    [
        {"vendor": "metax"},
        {"accelerator": "C500"},
        {"hardware_runtime": "maca"},
        {"worker_generation": 9},
        {"compatibility_digest": digest("e")},
        {"measured_at": NOW - timedelta(minutes=6)},
    ],
)
def test_review_rejects_wrong_bw_worker_observation(change):
    p, rev, facts = fixture()
    facts[0] = facts[0].model_copy(update=change)
    with pytest.raises(DeepLinkArtifactMismatch):
        review_role_artifacts(
            p,
            "plain",
            allowlist=rev,
            observations=facts,
            current_generations={1: 5, 2: 5},
            now=NOW,
        )
