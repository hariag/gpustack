"""Names shared by the Dynamo deployment validator and launcher."""

DYNAMO_FRONTEND = "Dynamo Frontend"
DYNAMO_VERSION = "1.7.1"
DYNAMO_LMCACHE_MODE = "dynamo-nixl-lmcache"
DYNAMO_PD_MODES = frozenset({"dynamo-nixl", DYNAMO_LMCACHE_MODE})
DYNAMO_STOCK_VLLM_IMAGE = "nvcr.io/nvidia/ai-dynamo/vllm-runtime:1.7.1"
# Dynamo 1.7.1 reads DYN_SYSTEM_PORT as a signed 16-bit integer.
DYNAMO_MAX_SYSTEM_PORT = 32767
DYNAMO_DEFAULT_SERVICE_PORT_RANGE = "32000-32767"
DYNAMO_SERVICE_PORT_RANGE_ENV = "GPUSTACK_DYNAMO_SERVICE_PORT_RANGE"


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
DYNAMO_ENDPOINTS_ENV = "GPUSTACK_DYNAMO_ETCD_ENDPOINTS"
DYNAMO_PREFIX_ENV = "GPUSTACK_DYNAMO_NAMESPACE_PREFIX"
DYNAMO_MANAGED_ENV_PREFIXES = (
    "ETCD_",
    "DYN_",
    "VLLM_NIXL_SIDE_CHANNEL_",
    "LMCACHE_",
    "GPUSTACK_DYNAMO_",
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
