import pytest

from tokenflash.policies.base import WorkerFilterChain
from tokenflash.scheduler.scheduler import placement_worker_filters
from tokenflash.schemas.model_sets import ModelSpec
from tokenflash.schemas.models import BackendEnum, GPUSelector, Model, SourceEnum
from tokenflash.schemas.nim_recipes import MODE
from tokenflash.schemas.workers import (
    GPUDeviceStatus,
    Worker,
    WorkerStateEnum,
    WorkerStatus,
)
from tokenflash.utils.source_revision import (
    HF_ENDPOINT_KEY,
    PUBLIC_HF_ENDPOINT,
    REVISION,
)

PIN = {REVISION: "a" * 40}
MIRROR = {**PIN, HF_ENDPOINT_KEY: PUBLIC_HF_ENDPOINT}
FEATURES = ("nim_recipe_v1", "source_revision_v1", "public_hf_v1")


def _worker(number, features):
    return Worker(
        id=number,
        name=f"worker-{number}",
        cluster_id=1,
        state=WorkerStateEnum.READY,
        status=WorkerStatus(
            model_artifact_features=list(features),
            gpu_devices=[
                GPUDeviceStatus(name="GPU", vendor="nvidia", type="cuda", index=0)
            ],
        ),
    )


def _model(kind, env):
    return kind.model_construct(
        name="example",
        source=SourceEnum.HUGGING_FACE,
        huggingface_repo_id="vendor/model",
        backend=BackendEnum.CUSTOM if MODE in env else BackendEnum.VLLM,
        image_name="example/engine:1",
        cluster_id=1,
        env=env,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", [ModelSpec, Model], ids=["evaluation", "scheduling"])
@pytest.mark.parametrize(
    "env,required",
    [
        ({}, ()),
        ({"HF_ENDPOINT": "https://huggingface.co"}, ()),
        ({MODE: "dedicated"}, FEATURES[:1]),
        (PIN, FEATURES[1:2]),
        (MIRROR, FEATURES[1:]),
        ({**MIRROR, MODE: "vllm"}, FEATURES),
    ],
)
async def test_placement_requires_every_requested_artifact_feature(kind, env, required):
    workers = [
        _worker(1, []),
        _worker(2, FEATURES[:1]),
        _worker(3, FEATURES[1:2]),
        _worker(4, FEATURES[1:]),
        _worker(5, FEATURES),
        _worker(6, FEATURES[2:]),
    ]
    filters = placement_worker_filters(_model(kind, env), None)
    kept, messages = await WorkerFilterChain(filters).filter(workers)
    assert [w.id for w in kept] == [
        w.id for w in workers if set(required) <= set(w.status.model_artifact_features)
    ]
    if required:
        assert all(feature in " ".join(messages) for feature in required)
    else:
        assert not any(feature in " ".join(messages) for feature in FEATURES)


@pytest.mark.asyncio
async def test_manual_gpu_on_old_worker_reports_upgrade_without_switching_worker():
    model = _model(ModelSpec, MIRROR)
    model.gpu_selector = GPUSelector(gpu_ids=["worker-1:cuda:0"])
    workers = [_worker(1, FEATURES[:2]), _worker(2, FEATURES)]
    filters = placement_worker_filters(model, None)
    kept, messages = await WorkerFilterChain(filters).filter(workers)
    assert kept == []
    assert any("Upgrade" in m and "public_hf_v1" in m for m in messages)
