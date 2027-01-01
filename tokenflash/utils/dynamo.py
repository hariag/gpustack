"""Runtime constants and Worker settings for managed Dynamo."""

import re
from typing import Optional
from urllib.parse import urlsplit

DYNAMO_FRONTEND = "Dynamo Frontend"
DYNAMO_VERSION = "1.7.1"
DYNAMO_LMCACHE_CPU_GIB = 1
DYNAMO_LMCACHE_MODE = "dynamo-nixl-lmcache"
DYNAMO_SGLANG_MODE = "dynamo-sglang-nixl"
DYNAMO_SGLANG_BACKEND = "Dynamo SGLang"
DYNAMO_BACKENDS = frozenset({"Dynamo", DYNAMO_SGLANG_BACKEND})
DYNAMO_MODE_BACKENDS = {
    "dynamo-nixl": "Dynamo",
    DYNAMO_LMCACHE_MODE: "Dynamo",
    DYNAMO_SGLANG_MODE: DYNAMO_SGLANG_BACKEND,
}
DYNAMO_PD_MODES = frozenset(DYNAMO_MODE_BACKENDS)
DYNAMO_SGLANG_IMAGE = "nvcr.io/nvidia/ai-dynamo/sglang-runtime:1.7.1"
DYNAMO_SGLANG_MEMORY_FRACTION = 0.80
DYNAMO_STOCK_VLLM_IMAGE = "nvcr.io/nvidia/ai-dynamo/vllm-runtime:1.7.1"
# Dynamo 1.7.1 reads DYN_SYSTEM_PORT as a signed 16-bit integer.
DYNAMO_MAX_SYSTEM_PORT = 32767
DYNAMO_DEFAULT_SERVICE_PORT_RANGE = "32000-32767"
DYNAMO_SERVICE_PORT_RANGE_ENV = "TOKENFLASH_DYNAMO_SERVICE_PORT_RANGE"


def dynamo_service_port_range(worker_range: str, override: str = "") -> str:
    """Use a low Worker range when configured, otherwise a Dynamo-only range."""
    configured = override.strip() or worker_range
    try:
        start, end = map(int, configured.split("-"))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("Provide a Dynamo port range as N1-N2.") from exc
    if not (1 <= start <= end <= 65535):
        raise ValueError("Invalid Dynamo service port range.")
    if override and end > DYNAMO_MAX_SYSTEM_PORT:
        raise ValueError("Dynamo service ports must be at most 32767.")
    if start > DYNAMO_MAX_SYSTEM_PORT:
        return DYNAMO_DEFAULT_SERVICE_PORT_RANGE
    return f"{start}-{min(end, DYNAMO_MAX_SYSTEM_PORT)}"


DYNAMO_GPU_MEMORY_UTILIZATION = 0.90
DYNAMO_ENDPOINTS_ENV = "TOKENFLASH_DYNAMO_ETCD_ENDPOINTS"
DYNAMO_PREFIX_ENV = "TOKENFLASH_DYNAMO_NAMESPACE_PREFIX"
DYNAMO_TRUSTED_LMCACHE_TRACE_IMAGE_ENV = "TOKENFLASH_DYNAMO_TRUSTED_LMCACHE_TRACE_IMAGE"
DYNAMO_MANAGED_ENV_PREFIXES = (
    "ETCD_",
    "DYN_",
    "VLLM_NIXL_SIDE_CHANNEL_",
    "LMCACHE_",
    "SGLANG_",
    "TOKENFLASH_DYNAMO_",
)
DYNAMO_MANAGED_ENV = frozenset(
    {
        DYNAMO_ENDPOINTS_ENV,
        DYNAMO_PREFIX_ENV,
        "PYTHONHASHSEED",
    }
)
DYNAMO_ENGINE_PARAMETERS = frozenset(
    {
        "--enforce-eager",
        "--gpu-memory-utilization",
        "--max-model-len",
        "--max-num-batched-tokens",
        "--max-num-seqs",
        "--no-enable-prefix-caching",
        "--enable-prefix-caching",
        "--seed",
    }
)


def is_trusted_dynamo_lmcache_trace_image(image: str, configured: str) -> bool:
    """Accept only an exact repository digest chosen by the Worker administrator."""
    # Tags, short IDs, and bare config digests do not bind a registry manifest.
    # Use the exact string from the role image, with no wildcard or alias.
    configured = configured.strip()
    return image == configured and bool(
        re.fullmatch(
            r"[a-z0-9][a-z0-9.-]*(?::[0-9]+)?"
            r"(?:/[a-z0-9][a-z0-9_.-]*)+@sha256:[0-9a-f]{64}",
            configured,
        )
    )


def dynamo_cache_memory(mode: Optional[str], role: Optional[str]) -> int:
    """Host memory consumed by the managed cache, not by model loading."""
    if mode == DYNAMO_LMCACHE_MODE and role == "prefill":
        return DYNAMO_LMCACHE_CPU_GIB * 1024**3
    return 0


def dynamo_discovery_settings(endpoints: str, prefix: str) -> tuple[str, str]:
    """Validate Worker-owned coordinates without performing network I/O."""
    try:
        urls = [urlsplit(value.strip()) for value in endpoints.split(",")]
        valid = all(
            url.scheme in ("http", "https")
            and url.hostname
            and url.port
            and url.username is None
            and url.password is None
            and url.path in ("", "/")
            and not url.query
            and not url.fragment
            for url in urls
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(
            f"Configure {DYNAMO_ENDPOINTS_ENV} on each Dynamo Worker "
            "with private etcd HTTP(S) endpoints including explicit ports."
        )
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,23}", prefix):
        raise ValueError(
            f"Configure {DYNAMO_PREFIX_ENV} on each Dynamo Worker "
            "with an installation-specific lowercase prefix (1–24 characters)."
        )
    return ",".join(value.strip() for value in endpoints.split(",")), prefix


def dynamo_worker_config_available(worker) -> bool:
    """Distinguish an old Worker report from an explicitly invalid config."""
    return (
        getattr(getattr(worker, "status", None), "dynamo_discovery_configured", None)
        is not False
    )


def dynamo_engine_entry(mode: Optional[str], role: str) -> list[str]:
    """Refuse an unusable LMCache extension before serving the first request."""
    if mode == DYNAMO_SGLANG_MODE:
        return ["-m", "dynamo.sglang"]
    if mode != DYNAMO_LMCACHE_MODE or role != "prefill":
        return ["-m", "dynamo.vllm"]
    probe = (
        "import os, sys, torch, lmcache.cuda_ops; "
        "from lmcache.integration.vllm.vllm_v1_adapter "
        "import LMCacheConnectorV1Impl; "
        "os.execv(sys.executable, [sys.executable, '-m', 'dynamo.vllm', "
        "*sys.argv[1:]])"
    )
    return ["-c", probe]


def dynamo_memory_tuning(mode: Optional[str]) -> tuple[str, float]:
    """Flag and default shared by placement, launch and review."""
    if mode == DYNAMO_SGLANG_MODE:
        return "mem-fraction-static", DYNAMO_SGLANG_MEMORY_FRACTION
    return "gpu-memory-utilization", DYNAMO_GPU_MEMORY_UTILIZATION
