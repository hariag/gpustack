"""Same-host BW150 role review: inventory and immutable artifact must agree."""

from copy import deepcopy
from datetime import timedelta
from uuid import UUID

import pytest
from pydantic import ValidationError

from gpustack.api.exceptions import BadRequestException
from gpustack.schemas.deeplink import DeepLinkBW150LocalPD
from gpustack.schemas.models import ModelCreate
from gpustack.schemas.pd_mode_resolution import PDDeploymentResolveRequest
from gpustack.server.pd.deeplink_artifacts import (
    BW150DeviceIdentity,
    BW150InventoryObservation,
    DeepLinkArtifactMismatch,
    ReviewedRoleArtifact,
    RoleArtifactObservation,
    RoleRuntimeArtifact,
    profile_digest,
    review_role_artifacts,
    verify_bw150_role_device,
)
from gpustack.server.pd.mode_resolver import (
    resolve_pd_deployment,
    resolution_can_commit,
)
from gpustack.validation.pd import validate_pd_config
from hack.deeplink.test_bw150_native_review import NOW, digest, spec


def local_spec():
    model = deepcopy(spec())
    profile = model["disaggregation"]["deeplink_staged_profile"]
    profile["profile"] = "deeplink-bw150-local-pd"
    profile["decode"].update(
        vendor="hygon",
        accelerator="BW150",
        runtime="dcu",
        image=profile["prefill"]["image"],
    )
    return model


def fixtures():
    profile = DeepLinkBW150LocalPD.model_validate(
        local_spec()["disaggregation"]["deeplink_staged_profile"]
    )
    runtime = RoleRuntimeArtifact(
        platform="linux/amd64",
        base_manifest=profile.prefill.image,
        launch_manifest=profile.prefill.image,
        overlay_digest=digest("a"),
        mapped_libraries_digest=digest("b"),
        hma_enabled=False,
        lmcache_native_digest=digest("c"),
    )
    reviews, facts, inventory = [], [], []
    for i, role in enumerate(("prefill", "decode")):
        identity = BW150DeviceIdentity(
            worker_uuid="fixture-registered-worker",
            gpu_uuid=f"GPU-{i + 1:x}",
            pci_bdf=f"0000:{i + 1:02x}:00.0",
            gpu_index=i,
        )
        review = ReviewedRoleArtifact(
            profile_digest=profile_digest(profile),
            flavor="lmcache-composed",
            role=role,
            runtime=runtime,
        )
        fact = RoleArtifactObservation(
            **review.model_dump(),
            worker_id=1,
            worker_generation=5,
            vendor="hygon",
            accelerator="BW150",
            hardware_runtime="dcu",
            compatibility_digest=digest("d"),
            measured_at=NOW,
            device=identity,
        )
        current = BW150InventoryObservation(
            worker_id=1, worker_generation=5, device=identity, measured_at=NOW
        )
        reviews.append(review)
        facts.append(fact)
        inventory.append(current)
    return profile, reviews, facts, inventory


def run(profile, reviews, facts, inventory, **kwargs):
    return review_role_artifacts(
        profile,
        kwargs.pop("flavor", "lmcache-composed"),
        allowlist=reviews,
        observations=facts,
        current_devices=inventory,
        current_generations=kwargs.pop("generations", {1: 5, 2: 5}),
        now=NOW,
        **kwargs,
    )


def test_same_worker_distinct_native_devices_and_same_image():
    p, r, f, i = fixtures()
    selected = run(p, r, f, i)
    assert selected["prefill"].worker_id == selected["decode"].worker_id == 1
    assert (
        selected["prefill"].artifact.pull_reference
        == selected["decode"].artifact.pull_reference
    )
    assert selected["prefill"].device.gpu_index == 0
    assert selected["decode"].device.gpu_index == 1


@pytest.mark.parametrize("field", ["gpu_uuid", "pci_bdf", "gpu_index"])
def test_same_physical_device_rejected_even_if_other_values_differ(field):
    p, r, f, i = fixtures()
    d = f[1].device.model_copy(update={field: getattr(f[0].device, field)})
    f[1] = f[1].model_copy(update={"device": d})
    i[1] = i[1].model_copy(update={"device": d})
    with pytest.raises(DeepLinkArtifactMismatch, match="distinct physical"):
        run(p, r, f, i)


@pytest.mark.parametrize(
    "change",
    [
        {"worker_id": 2},
        {"worker_generation": 7},
        {"device": None},
        {"vendor": "nvidia"},
        {"hardware_runtime": "cuda"},
        {"compatibility_digest": digest("e")},
        {"measured_at": NOW - timedelta(minutes=6)},
    ],
)
def test_inconsistent_role_observation_fails(change):
    p, r, f, i = fixtures()
    f[1] = f[1].model_copy(update=change)
    with pytest.raises(DeepLinkArtifactMismatch):
        run(p, r, f, i)


def test_same_host_must_match_registration_uuid():
    p, r, f, i = fixtures()
    f[1] = f[1].model_copy(
        update={
            "device": f[1].device.model_copy(update={"worker_uuid": "another-worker"})
        }
    )
    with pytest.raises(DeepLinkArtifactMismatch, match="identity mismatch"):
        run(p, r, f, i)


@pytest.mark.parametrize(
    "kind",
    [
        "missing",
        "duplicate",
        "wrong_index",
        "wrong_uuid",
        "wrong_pci",
        "stale",
        "future",
        "wrong_generation",
        "wrong_worker_uuid",
    ],
)
def test_inventory_needs_current_exact_distinct_native_map(kind):
    p, r, f, i = fixtures()
    if kind == "missing":
        i = i[:1]
    elif kind == "duplicate":
        i.append(i[1])
    elif kind == "wrong_index":
        i[1] = i[1].model_copy(
            update={"device": i[1].device.model_copy(update={"gpu_index": 9})}
        )
    elif kind == "wrong_uuid":
        i[1] = i[1].model_copy(
            update={"device": i[1].device.model_copy(update={"gpu_uuid": "GPU-a"})}
        )
    elif kind == "wrong_pci":
        i[1] = i[1].model_copy(
            update={
                "device": i[1].device.model_copy(update={"pci_bdf": "0000:0a:00.0"})
            }
        )
    elif kind == "stale":
        i[1] = i[1].model_copy(update={"measured_at": NOW - timedelta(minutes=6)})
    elif kind == "future":
        i[1] = i[1].model_copy(update={"measured_at": NOW + timedelta(seconds=1)})
    elif kind == "wrong_generation":
        i[1] = i[1].model_copy(update={"worker_generation": 6})
    else:
        i[1] = i[1].model_copy(
            update={"device": i[1].device.model_copy(update={"worker_uuid": "wrong"})}
        )
    with pytest.raises(DeepLinkArtifactMismatch):
        run(p, r, f, i)


def test_no_inventory_or_current_generation_fails():
    p, r, f, i = fixtures()
    with pytest.raises(DeepLinkArtifactMismatch):
        run(p, r, f, [])
    with pytest.raises(DeepLinkArtifactMismatch):
        run(p, r, f, i, generations={})


@pytest.mark.parametrize(
    "change",
    [{"lmcache_native_digest": None}, {"hma_enabled": True}, {"overlay_digest": None}],
)
def test_native_lmcache_prefill_requires_corrected_runtime(change):
    p, r, f, i = fixtures()
    runtime = r[0].runtime.model_copy(update=change)
    r[0] = r[0].model_copy(update={"runtime": runtime})
    f[0] = f[0].model_copy(update={"runtime": runtime})
    with pytest.raises(DeepLinkArtifactMismatch):
        run(p, r, f, i)


def test_same_image_different_overlay_rejected():
    p, r, f, i = fixtures()
    runtime = r[1].runtime.model_copy(update={"overlay_digest": digest("f")})
    r[1] = r[1].model_copy(update={"runtime": runtime})
    f[1] = f[1].model_copy(update={"runtime": runtime})
    with pytest.raises(DeepLinkArtifactMismatch, match="same launch artifact"):
        run(p, r, f, i)


def test_plain_flavor_and_client_device_claim_rejected():
    p, r, f, i = fixtures()
    with pytest.raises(DeepLinkArtifactMismatch, match="composed flavor"):
        run(p, r, f, i, flavor="plain")
    request = local_spec()
    request["disaggregation"]["deeplink_staged_profile"]["prefill"]["device"] = f[
        0
    ].device.model_dump()
    with pytest.raises(ValidationError):
        ModelCreate.model_validate(request)


@pytest.mark.parametrize(
    "field,value",
    [
        ("gpu_uuid", "GPU-0"),
        ("gpu_uuid", "board-serial"),
        ("pci_bdf", "0a:00.0"),
        ("gpu_index", -1),
        ("worker_uuid", ""),
    ],
)
def test_device_identity_shape(field, value):
    _, _, f, _ = fixtures()
    with pytest.raises(ValidationError):
        BW150DeviceIdentity.model_validate(
            dict(f[0].device.model_dump(), **{field: value})
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options", [{}, {"plan_verified": True}, {"for_evaluation": True}]
)
async def test_native_api_remains_fail_closed(options):
    model = ModelCreate.model_validate(dict(local_spec(), replicas=0))
    with pytest.raises(BadRequestException) as e:
        await validate_pd_config(None, model, **options)
    assert "BW150 local PD" in e.value.message


def test_preview_never_commits_unverified_local_profile():
    req = PDDeploymentResolveRequest.model_validate({"deployment": local_spec()})
    result = resolve_pd_deployment(req.deployment, {"hygon"}, {}, {})
    assert result.status == "mismatch" and not resolution_can_commit(result)
    assert result.plan is None and result.preview_token is None
    assert result.reasons[0].code == "deeplink_staged_unverified"


def test_role_runtime_hip_uuid_agrees_with_rsmi_and_pci():
    _, _, facts, _ = fixtures()
    for n, role in enumerate(facts, 1):
        verify_bw150_role_device(
            role.device,
            hip_uuid=str(UUID(bytes=f"{n:016x}".encode("ascii"))),
            pci_bdf=role.device.pci_bdf,
            visible_device_count=1,
        )


@pytest.mark.parametrize(
    "change",
    [
        {"visible_device_count": 2},
        {"visible_device_count": 0},
        {"hip_uuid": str(UUID(bytes=b"0000000000000002"))},
        {"hip_uuid": str(UUID(bytes=b"0000000000000000"))},
        {"hip_uuid": "00000000-0000-0000-0000-000000000001"},
        {"hip_uuid": "not-a-uuid"},
        {"pci_bdf": "0000:02:00.0"},
    ],
)
def test_role_runtime_wrong_mapping_rejected(change):
    _, _, facts, _ = fixtures()
    args = dict(
        hip_uuid=str(UUID(bytes=b"0000000000000001")),
        pci_bdf=facts[0].device.pci_bdf,
        visible_device_count=1,
    )
    args.update(change)
    with pytest.raises(DeepLinkArtifactMismatch):
        verify_bw150_role_device(facts[0].device, **args)
