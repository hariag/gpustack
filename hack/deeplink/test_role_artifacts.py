from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from gpustack.schemas.deeplink import DeepLinkC500To6000D
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    ReviewedRoleArtifact,
    RoleArtifactObservation,
    RoleRuntimeArtifact,
    profile_digest,
    review_role_artifacts,
)
from hack.deeplink.test_heterogeneous_contract import _model

NOW = datetime(2026, 12, 17, tzinfo=timezone.utc)


def _digest(ch):
    return "sha256:" + ch * 64


def _fixtures(flavor="plain"):
    profile = DeepLinkC500To6000D.model_validate(
        _model()["disaggregation"]["deeplink_staged_profile"]
    )
    reviews, facts = [], []
    for worker_id, role in enumerate(("prefill", "decode"), start=1):
        endpoint = getattr(profile, role)
        runtime = RoleRuntimeArtifact(
            platform="linux/amd64",
            base_manifest=endpoint.image,
            launch_manifest=endpoint.image,
            overlay_digest=_digest("a") if role == "decode" else None,
            mapped_libraries_digest=_digest("b"),
            hma_enabled=(flavor == "plain"),
        )
        if role == "prefill" and flavor == "lmcache-composed":
            runtime = runtime.model_copy(
                update={
                    "overlay_digest": _digest("c"),
                    "layout_adapter_digest": _digest("d"),
                }
            )
        review = ReviewedRoleArtifact(
            profile_digest=profile_digest(profile),
            flavor=flavor,
            role=role,
            runtime=runtime,
        )
        observation = RoleArtifactObservation(
            **review.model_dump(),
            worker_id=worker_id,
            worker_generation=5,
            vendor=endpoint.vendor,
            accelerator=endpoint.accelerator,
            hardware_runtime=endpoint.runtime,
            compatibility_digest=_digest("e"),
            measured_at=NOW,
        )
        reviews.append(review)
        facts.append(observation)
    return profile, reviews, facts


def _run(profile, reviews, facts, flavor="plain", generations=None):
    return review_role_artifacts(
        profile,
        flavor,
        allowlist=reviews,
        observations=facts,
        current_generations={1: 5, 2: 5} if generations is None else generations,
        now=NOW,
    )


def test_default_has_no_reviewed_artifacts():
    profile, _, _ = _fixtures()
    with pytest.raises(DeepLinkArtifactMismatch, match="missing or ambiguous"):
        review_role_artifacts(profile, "plain", now=NOW)


@pytest.mark.parametrize("flavor", ["plain", "lmcache-composed"])
def test_reviewed_exact_bundle_projects_immutable_native_artifacts(flavor):
    profile, reviews, facts = _fixtures(flavor)
    selected = _run(profile, reviews, facts, flavor=flavor)
    assert selected["decode"].artifact.pull_reference == profile.decode.image
    assert selected["decode"].managed_overlay_digest == _digest("a")
    assert selected["decode"].worker_generation == 5
    assert selected["prefill"].managed_overlay_digest == (
        _digest("c") if flavor == "lmcache-composed" else None
    )


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"vendor": "metax"}, "wrong hardware"),
        ({"worker_id": 1}, "workers must be distinct"),
        ({"worker_generation": 6}, "worker generation"),
        ({"compatibility_digest": _digest("a")}, "compatibility digests differ"),
        ({"measured_at": NOW - timedelta(minutes=6)}, "observation time"),
        ({"measured_at": NOW + timedelta(seconds=1)}, "observation time"),
    ],
)
def test_rejects_conflicting_or_stale_worker_facts(change, error):
    profile, reviews, facts = _fixtures()
    facts[1] = facts[1].model_copy(update=change)
    with pytest.raises(DeepLinkArtifactMismatch, match=error):
        _run(profile, reviews, facts)


def test_disallows_ambiguous_approved_bundle_and_unobserved_worker():
    profile, reviews, facts = _fixtures()
    with pytest.raises(DeepLinkArtifactMismatch, match="ambiguous reviewed bundle"):
        _run(profile, reviews + [reviews[0]], facts)
    with pytest.raises(DeepLinkArtifactMismatch, match="worker observation"):
        _run(profile, reviews, facts[:1])
    with pytest.raises(DeepLinkArtifactMismatch, match="worker generation"):
        _run(profile, reviews, facts, generations={1: 5})


def test_rejects_a_stock_decode_even_if_declared_in_both_inputs():
    profile, reviews, facts = _fixtures()
    stock = reviews[1].runtime.model_copy(update={"overlay_digest": None})
    reviews[1] = reviews[1].model_copy(update={"runtime": stock})
    facts[1] = facts[1].model_copy(update={"runtime": stock})
    with pytest.raises(DeepLinkArtifactMismatch, match="stock image"):
        _run(profile, reviews, facts)


def test_rejects_changed_loaded_library_digest():
    profile, reviews, facts = _fixtures()
    loaded = facts[1].runtime.model_copy(
        update={"mapped_libraries_digest": _digest("f")}
    )
    facts[1] = facts[1].model_copy(update={"runtime": loaded})
    with pytest.raises(DeepLinkArtifactMismatch, match="artifact mismatch"):
        _run(profile, reviews, facts)


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"layout_adapter_digest": None}, "layout adapter"),
        ({"hma_enabled": True}, "HMA"),
    ],
)
def test_composed_profile_requires_its_own_hma_and_layout_adapter(change, error):
    profile, reviews, facts = _fixtures("lmcache-composed")
    measured = facts[0].runtime.model_copy(update=change)
    reviews[0] = reviews[0].model_copy(update={"runtime": measured})
    facts[0] = facts[0].model_copy(update={"runtime": measured})
    with pytest.raises(DeepLinkArtifactMismatch, match=error):
        _run(profile, reviews, facts, flavor="lmcache-composed")


def test_derived_image_and_overlay_cannot_both_be_approved():
    _, reviews, _ = _fixtures()
    with pytest.raises(ValidationError, match="not both"):
        RoleRuntimeArtifact.model_validate(
            dict(
                reviews[1].runtime.model_dump(),
                launch_manifest="review.invalid/build@" + _digest("f"),
            )
        )
