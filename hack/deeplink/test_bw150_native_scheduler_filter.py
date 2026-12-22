from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from gpustack.policies.worker_filters.pd_mode_filter import PDModeRuntimeFilter
from gpustack.schemas.deeplink import DeepLinkBW150LocalPD
from gpustack.schemas.models import DisaggregationSpec
from gpustack.schemas.workers import WorkerStateEnum
from hack.deeplink.test_bw150_local_pd import local_spec
from hack.deeplink.test_bw150_native_launch import setup


def profile():
    return DeepLinkBW150LocalPD.model_validate(
        local_spec()["disaggregation"]["deeplink_staged_profile"]
    )


def model(p=None):
    return SimpleNamespace(
        disaggregation=DisaggregationSpec(
            mode="vllm-nixl",
            topology="pd",
            kv_load_failure_policy="fail",
            deeplink_staged_profile=p,
        )
    )


def worker(manufacturer="hygon", fault=None):
    now = datetime.now(timezone.utc)
    devs = [
        SimpleNamespace(
            index=i,
            device_index=i + 1,
            uuid=f"GPU-{i+1:x}",
            vendor=manufacturer,
            name="BW150",
            type="dtk",
        )
        for i in range(2)
    ]
    receipt = SimpleNamespace(
        worker_id=7,
        worker_uuid="native-worker",
        server_generation=uuid4(),
        server_sequence=2,
        server_received_at=now,
        collected_at=now,
        devices=tuple(
            SimpleNamespace(
                gpu_index=x.index, gpu_uuid=x.uuid, device_index=x.device_index
            )
            for x in devs
        ),
    )
    if fault == "other_model":
        devs[1].name = "BW1100"
    if fault == "no_receipt":
        receipt = None
    elif fault == "stale":
        receipt.server_received_at = now - timedelta(minutes=6)
    elif fault == "bad_generation":
        receipt.server_generation = None
    elif fault == "foreign_receipt":
        receipt.worker_id = 8
    elif fault == "unknown_device":
        receipt.devices[1].gpu_uuid = "GPU-4"
    elif fault == "duplicate":
        receipt.devices[1].gpu_uuid = receipt.devices[0].gpu_uuid
        receipt.devices[1].gpu_index = receipt.devices[0].gpu_index
        receipt.devices[1].device_index = receipt.devices[0].device_index
    return SimpleNamespace(
        id=7,
        worker_uuid="native-worker",
        deleted_at=None,
        state=WorkerStateEnum.READY,
        status=SimpleNamespace(
            gpu_devices=devs,
            native_bw150_inventory=receipt,
            native_inventory_received_at=(
                receipt.server_received_at if receipt else None
            ),
        ),
    )


@pytest.fixture
def reviewed(monkeypatch, tmp_path):
    import json

    a = setup(profile()).model_copy(
        update={"model_tree_v1_digest": "sha256:" + "0" * 64}
    )
    f = tmp_path / "private-policy.json"
    f.write_text(
        json.dumps(
            [
                dict(
                    artifact=a.model_dump(),
                    prefill_minimum_vram_bytes=1,
                    decode_minimum_vram_bytes=1,
                )
            ]
        )
    )
    f.chmod(0o600)
    monkeypatch.setenv("GPUSTACK_DEEPLINK_BW150_REVIEW_POLICY_FILE", str(f))
    return f


@pytest.mark.asyncio
async def test_reviewed_native_host_replaces_nvidia_recipe_only_for_this_profile(
    reviewed,
):
    h, n = worker(), worker("nvidia")
    kept, messages = await PDModeRuntimeFilter(model(profile())).filter([h, n])
    assert kept == [h] and "server-attested" in messages[0]
    kept, _ = await PDModeRuntimeFilter(model()).filter([h, n])
    assert kept == [n]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    [
        "other_model",
        "no_receipt",
        "stale",
        "bad_generation",
        "foreign_receipt",
        "unknown_device",
        "duplicate",
    ],
)
async def test_native_worker_rejects_missing_or_invalid_evidence(reviewed, fault):
    candidates, _ = await PDModeRuntimeFilter(model(profile())).filter(
        [worker(fault=fault)]
    )
    assert not candidates


@pytest.mark.asyncio
async def test_native_review_policy_does_not_fall_back_to_any_vendor(monkeypatch):
    monkeypatch.delenv("GPUSTACK_DEEPLINK_BW150_REVIEW_POLICY_FILE", raising=False)
    candidates, details = await PDModeRuntimeFilter(model(profile())).filter(
        [worker(), worker("nvidia")]
    )
    assert not candidates and "policy unavailable" in details[0]


@pytest.mark.asyncio
async def test_wrong_manifest_refuses_native_worker(reviewed):
    import json

    obj = json.loads(reviewed.read_text())
    obj[0]["artifact"]["base_manifest"] = "review.invalid/engine@sha256:" + "a" * 64
    reviewed.write_text(json.dumps(obj))
    candidates, details = await PDModeRuntimeFilter(model(profile())).filter([worker()])
    assert not candidates and "not reviewed" in details[0]


@pytest.mark.asyncio
async def test_cross_vendor_profile_does_not_inherit_native_same_host_filter(reviewed):
    from hack.deeplink.test_bw150_native_review import spec

    alternate = SimpleNamespace(
        disaggregation=DisaggregationSpec.model_validate(spec()["disaggregation"])
    )
    h, n = worker(), worker("nvidia")
    kept, _ = await PDModeRuntimeFilter(alternate).filter([h, n])
    assert kept == [n]
