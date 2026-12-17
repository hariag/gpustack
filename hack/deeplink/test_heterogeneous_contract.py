"""Exercise the staged contract through native deployment boundaries."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from gpustack.api.exceptions import BadRequestException
from gpustack.routes.pd_modes import list_pd_modes, list_pd_recipes
from gpustack.schemas.common import ListParams
from gpustack.schemas.deeplink import NVIDIA_DECODE_IMAGE
from gpustack.schemas.models import DisaggregationSpec, Model, ModelCreate, ModelUpdate
from gpustack.schemas.pd_mode_resolution import PDDeploymentResolveRequest
from gpustack.server.pd.mode_resolver import (
    resolve_pd_deployment,
    resolution_can_commit,
)
from gpustack.validation.pd import validate_pd_config


def _model():
    kv = dict(
        model="Qwen/Qwen3-0.6B",
        weights_digest="sha256:" + "1" * 64,
        tokenizer_digest="sha256:" + "2" * 64,
        attention_backend="FLASH_ATTN",
        model_dtype="float16",
        kv_dtype="float16",
        kv_layout="LBHNC",
        block_size=16,
        tensor_parallel_size=1,
        transfer="read",
    )
    return dict(
        name="review-c500-6000d",
        source="huggingface",
        huggingface_repo_id="Qwen/Qwen3-0.6B",
        backend="vLLM",
        disaggregation=dict(
            mode="vllm-nixl",
            topology="pd",
            deeplink_staged_profile=dict(
                profile="deeplink-c500-to-6000d",
                transport="nixl-ucx-tcp-cpu",
                prefill=dict(
                    role="prefill",
                    vendor="metax",
                    accelerator="C500",
                    runtime="maca",
                    vllm_version="0.30.0",
                    image="review.invalid/metax@sha256:" + "3" * 64,
                    kv=deepcopy(kv),
                ),
                decode=dict(
                    role="decode",
                    vendor="nvidia",
                    accelerator="RTX PRO 6000D",
                    runtime="cuda",
                    vllm_version="0.30.0",
                    image=NVIDIA_DECODE_IMAGE,
                    kv=deepcopy(kv),
                ),
            ),
        ),
    )


@pytest.mark.parametrize(
    ("path", "wrong"),
    [
        (("transport",), "nixl-rdma"),
        (("prefill", "role"), "decode"),
        (("prefill", "vendor"), "nvidia"),
        (("prefill", "runtime"), "cuda"),
        (("prefill", "image"), "review.invalid/metax:latest"),
        (("prefill", "image"), "sha256:" + "3" * 64),
        (("prefill", "image"), NVIDIA_DECODE_IMAGE),
        (("decode", "accelerator"), "H100"),
        (("decode", "image"), "docker.io/vllm/vllm-openai@sha256:" + "4" * 64),
        (("decode", "vllm_version"), "0.33.0"),
        (("decode", "kv", "attention_backend"), "FLASHINFER"),
        (("decode", "kv", "kv_layout"), "LBNHC"),
        (("decode", "kv", "transfer"), "write"),
        (("decode", "kv", "block_size"), 32),
        (("decode", "kv", "weights_digest"), "sha256:" + "4" * 64),
        (("decode", "kv", "tokenizer_digest"), "sha256:" + "4" * 64),
        (("attestation",), {"verified": True}),
    ],
)
def test_rejects_wrong_contract(path, wrong):
    model = _model()
    target = model["disaggregation"]["deeplink_staged_profile"]
    for component in path[:-1]:
        target = target[component]
    target[path[-1]] = wrong
    with pytest.raises(ValidationError):
        ModelCreate.model_validate(model)


@pytest.mark.parametrize(
    "change",
    [
        {"mode": "custom"},
        {"topology": "epd"},
        {"vendor": "nvidia"},
        {"features": ["lmcache"]},
        {"kv_load_failure_policy": "recompute"},
    ],
)
def test_profile_cannot_be_mixed_with_other_recipes_or_fallback(change):
    model = _model()
    model["disaggregation"].update(change)
    with pytest.raises(ValidationError):
        ModelCreate.model_validate(model)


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
async def test_model_admission_rejects_staged_profile_before_lookup(options):
    config = ModelCreate.model_validate(dict(_model(), replicas=0))
    with pytest.raises(BadRequestException) as error:
        await validate_pd_config(None, config, **options)
    assert "server-verified live KV-transfer" in error.value.message


@pytest.mark.asyncio
async def test_sparse_updates_cannot_inherit_staged_state_past_admission():
    values = _model()
    values["disaggregation"] = DisaggregationSpec.model_validate(
        values["disaggregation"]
    )
    stored = Model(**values)
    request = ModelUpdate.model_construct(replicas=0)
    with pytest.raises(BadRequestException) as error:
        await validate_pd_config(
            None, request, stored=stored, skip_runtime_availability=True
        )
    assert "staged only" in error.value.message


def test_native_resolver_must_not_fall_back_to_homogeneous_nixl():
    request = PDDeploymentResolveRequest.model_validate({"deployment": _model()})
    result = resolve_pd_deployment(request.deployment, {"metax", "nvidia"}, {}, {})
    assert result.status == "mismatch"
    assert [reason.code for reason in result.reasons] == ["deeplink_staged_unverified"]
    assert not resolution_can_commit(result)
    assert result.plan is None and result.preview_token is None


@pytest.mark.asyncio
async def test_profile_default_off_and_no_catalog_advertisement():
    assert DisaggregationSpec(mode="vllm-nixl").deeplink_staged_profile is None
    params = ListParams(page=0, perPage=0, watch=False, sort_by=None)
    assert not (await list_pd_modes(params=params, search="deeplink")).items
    assert not (await list_pd_recipes(q="deeplink")).items
