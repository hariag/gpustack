"""Names shared by the Dynamo deployment validator and launcher."""

DYNAMO_FRONTEND = "Dynamo Frontend"
DYNAMO_VERSION = "1.7.1"
DYNAMO_GPU_MEMORY_UTILIZATION = 0.90
DYNAMO_ENDPOINTS_ENV = "GPUSTACK_DYNAMO_ETCD_ENDPOINTS"
DYNAMO_PREFIX_ENV = "GPUSTACK_DYNAMO_NAMESPACE_PREFIX"
DYNAMO_MANAGED_ENV_PREFIXES = ("ETCD_", "DYN_", "VLLM_NIXL_SIDE_CHANNEL_")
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
