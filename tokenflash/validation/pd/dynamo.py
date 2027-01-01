"""Admission rules for the managed Dynamo vLLM recipe."""

from math import isfinite

from tokenflash.api.exceptions import BadRequestException
from tokenflash.schemas.models import (
    ModelSpecBase,
    get_backend,
    is_gguf_model,
    role_effective_model,
)
from tokenflash.utils.command import flatten_to_argv
from tokenflash.utils.dynamo import (
    DYNAMO_BACKENDS,
    DYNAMO_ENGINE_PARAMETERS,
    DYNAMO_FRONTEND,
    DYNAMO_LMCACHE_MODE,
    DYNAMO_MANAGED_ENV,
    DYNAMO_MANAGED_ENV_PREFIXES,
    DYNAMO_MODE_BACKENDS,
    DYNAMO_PD_MODES,
    DYNAMO_SGLANG_MODE,
    DYNAMO_STOCK_VLLM_IMAGE,
    DYNAMO_VERSION,
)
from tokenflash.validation.pd.effective import argument_groups

_SWITCHES = {
    "--enforce-eager",
    "--enable-prefix-caching",
    "--no-enable-prefix-caching",
}


_SGLANG_OPTIONS = {
    "--context-length",
    "--max-running-requests",
    "--max-prefill-tokens",
    "--mem-fraction-static",
    "--random-seed",
    "--disable-cuda-graph",
}


def _valid_option(flag, values):
    if flag in _SWITCHES or flag == "--disable-cuda-graph":
        return not values
    if len(values) != 1:
        return False
    try:
        value = values[0]
        if flag in ("--gpu-memory-utilization", "--mem-fraction-static"):
            fraction = float(value)
            return isfinite(fraction) and 0 < fraction <= 1
        number = int(value)
        # An explicitly set seed may be zero. Lengths and concurrency are
        # scheduler inputs, so they must be positive rather than sentinels.
        return number >= 0 if flag in ("--seed", "--random-seed") else number > 0
    except ValueError:
        return False


def _validate_argv(parameters, allowed):
    argv = flatten_to_argv(parameters or [])
    seen = set()
    for flag, values in argument_groups(argv, tokenized=True):
        option, separator, inline_value = values[0].partition("=")
        arguments = ([inline_value] if separator else []) + values[1:]
        if (
            option.partition("=")[0] != flag
            or flag not in allowed
            or flag in seen
            or not _valid_option(flag, arguments)
        ):
            raise BadRequestException(
                message="Invalid or unsupported Dynamo vLLM tuning option."
            )
        seen.add(flag)
    if {"--enable-prefix-caching", "--no-enable-prefix-caching"} <= seen:
        raise BadRequestException(
            message="Choose only one Dynamo prefix caching switch."
        )


def _validate_member(model, role, mode):
    effective = role_effective_model(model, role.name)
    allowed = (
        (_SGLANG_OPTIONS if mode == DYNAMO_SGLANG_MODE else DYNAMO_ENGINE_PARAMETERS)
        if role.name != "router"
        else frozenset()
    )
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
    uses_dynamo = get_backend(model) in DYNAMO_BACKENDS or any(
        role.backend in DYNAMO_BACKENDS | {DYNAMO_FRONTEND} for role in roles
    )
    spec = model.disaggregation
    managed = spec is not None and spec.mode in DYNAMO_PD_MODES
    if not uses_dynamo and not managed:
        return
    if not managed or get_backend(model) != DYNAMO_MODE_BACKENDS.get(spec.mode):
        raise BadRequestException(
            message="Choose a managed Dynamo + NIXL P/D recipe for this engine."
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
        effective = _validate_member(model, role, spec.mode)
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
        elif get_backend(effective) != DYNAMO_MODE_BACKENDS[spec.mode] or (
            effective.backend_version not in (None, "", DYNAMO_VERSION)
        ):
            raise BadRequestException(
                message=f"Dynamo P/D requires the matching {DYNAMO_VERSION} engine for both roles."
            )
        if effective.extended_kv_cache and effective.extended_kv_cache.enabled:
            raise BadRequestException(
                message="Dynamo does not support extended KV cache here."
            )
