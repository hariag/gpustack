"""Admission rules for the managed Dynamo vLLM recipe."""

from gpustack.api.exceptions import BadRequestException
from gpustack.schemas.models import (
    BackendEnum,
    ModelSpecBase,
    get_backend,
    is_gguf_model,
    role_effective_model,
)
from gpustack.utils.command import flatten_to_argv
from gpustack.utils.dynamo import (
    DYNAMO_ENGINE_PARAMETERS,
    DYNAMO_FRONTEND,
    DYNAMO_LMCACHE_MODE,
    DYNAMO_MANAGED_ENV,
    DYNAMO_MANAGED_ENV_PREFIXES,
    DYNAMO_PD_MODES,
    DYNAMO_STOCK_VLLM_IMAGE,
    DYNAMO_VERSION,
)
from gpustack.validation.pd.effective import argument_groups


def _validate_argv(parameters, allowed):
    argv = flatten_to_argv(parameters or [])
    seen = set()
    for flag, values in argument_groups(argv, tokenized=True):
        if flag not in allowed or flag in seen or len(values) > 2:
            raise BadRequestException(
                message="Dynamo supports only the documented vLLM tuning parameters."
            )
        seen.add(flag)


def _validate_member(model, role):
    effective = role_effective_model(model, role.name)
    allowed = DYNAMO_ENGINE_PARAMETERS if role.name != "router" else frozenset()
    _validate_argv(effective.backend_parameters, allowed)
    if effective.run_command or role.default_suppressions:
        raise BadRequestException(
            message="Dynamo manages its launch command and required parameters."
        )
    env = effective.env or {}
    if any(
        key in DYNAMO_MANAGED_ENV or key.startswith(DYNAMO_MANAGED_ENV_PREFIXES)
        for key in env
    ):
        raise BadRequestException(
            message="Dynamo discovery and transport environment are Worker-managed."
        )
    selector = effective.gpu_selector
    if (
        effective.gpu_type_selector
        or effective.distributed_inference_across_workers
        or (
            selector
            and (
                selector.gpus_per_replica not in (None, 1)
                or len(selector.gpu_ids or []) > 1
            )
        )
    ):
        raise BadRequestException(
            message="Each Dynamo Prefill or Decode replica requires one whole NVIDIA GPU."
        )
    return effective


def validate_dynamo_deployment(model: ModelSpecBase) -> None:
    roles = model.roles or []
    uses_dynamo = get_backend(model) == BackendEnum.DYNAMO or any(
        role.backend in (BackendEnum.DYNAMO, DYNAMO_FRONTEND) for role in roles
    )
    spec = model.disaggregation
    managed = spec is not None and spec.mode in DYNAMO_PD_MODES
    if not uses_dynamo and not managed:
        return
    if not managed or get_backend(model) != BackendEnum.DYNAMO:
        raise BadRequestException(
            message="Dynamo requires a managed Dynamo + NIXL P/D recipe."
        )
    if (
        spec.topology == "epd"
        or is_gguf_model(model)
        or {role.name for role in roles} != {"prefill", "decode", "router"}
    ):
        raise BadRequestException(
            message="Dynamo needs a non-GGUF model, Prefill, Decode and one CPU Frontend."
        )
    if (
        model.generic_proxy
        or model.gpu_type_selector
        or model.distributed_inference_across_workers
        or (model.speculative_config is not None and model.speculative_config.enabled)
    ):
        raise BadRequestException(
            message="Dynamo supports only whole-GPU P/D without proxy or speculation."
        )
    for role in roles:
        effective = _validate_member(model, role)
        if spec.mode == DYNAMO_LMCACHE_MODE and role.name == "prefill":
            image = role.image_name
            if (
                not image
                or image == DYNAMO_STOCK_VLLM_IMAGE
                or image.startswith("nvcr.io/nvidia/ai-dynamo/vllm-runtime@")
            ):
                raise BadRequestException(
                    message=(
                        "Dynamo + NIXL + LMCache requires a compatible derived "
                        "vLLM image on the Prefill role. The stock Dynamo 1.7.1 "
                        "image is not compatible."
                    )
                )
        if role.name == "router":
            if role.backend not in (None, DYNAMO_FRONTEND) or role.backend_version:
                raise BadRequestException(
                    message="Dynamo requires the unversioned Dynamo Frontend selection."
                )
        elif get_backend(effective) != BackendEnum.DYNAMO or (
            effective.backend_version not in (None, "", DYNAMO_VERSION)
        ):
            raise BadRequestException(
                message=f"Dynamo P/D requires the Dynamo {DYNAMO_VERSION} vLLM runtime."
            )
        if effective.extended_kv_cache and effective.extended_kv_cache.enabled:
            raise BadRequestException(
                message="Dynamo does not support extended KV cache here."
            )
