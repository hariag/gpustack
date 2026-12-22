"""Operator-installed, explicit frontend launcher for the private 0.33 profile."""

from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from gpustack.native_prefill.engine_bridge import install_managed_frontend
from gpustack.native_prefill.vllm033_owner import require_versions
from gpustack.prefill_owner_runtime import Binding


@dataclass(frozen=True)
class PrefillLaunch:
    # All fields come from the verified managed Worker runtime, not inference.
    model_path: Path
    published_name: str
    lmcache_port: int
    accelerator_memory_fraction: float = 0.32
    model_tokens: int = 2048
    block_size: int = 16

    def validate(self, binding):
        model = self.model_path.resolve(strict=True)
        if (
            not self.model_path.is_absolute()
            or not model.is_dir()
            or not model.joinpath("config.json").is_file()
            or not self.published_name
            or type(self.lmcache_port) is not int
            or not 1024 <= self.lmcache_port <= 65535
            or not 0.1 <= self.accelerator_memory_fraction <= 0.9
            or type(self.model_tokens) is not int
            or not 16 <= self.model_tokens <= 16384
            or self.block_size != 16
            or not 1 <= binding.ranks <= 8
        ):
            raise ValueError("unsupported managed Prefill launch profile")
        return model


def engine_args(launch: PrefillLaunch, binding: Binding):
    """Build the locked profile using official typed configuration."""
    require_versions()
    from vllm.config.kv_transfer import KVTransferConfig
    from vllm.engine.arg_utils import AsyncEngineArgs
    from vllm.v1.attention.backends.registry import AttentionBackendEnum

    model = launch.validate(binding)
    transfer = KVTransferConfig(
        kv_connector="MultiConnector",
        kv_role="kv_both",
        kv_load_failure_policy="fail",
        kv_connector_extra_config={
            "connectors": [
                {
                    "kv_connector": "GPUStackNativeOwnerV1",
                    "kv_connector_module_path": "gpustack.native_prefill.registered_lmcache058",
                    "kv_role": "kv_both",
                    "kv_connector_extra_config": {
                        "lmcache.mp.port": launch.lmcache_port
                    },
                },
                {
                    "kv_connector": "NixlConnector",
                    "kv_role": "kv_producer",
                    "kv_buffer_device": "cpu",
                    "kv_connector_extra_config": {"backends": ["UCX"]},
                },
            ]
        },
    )
    return AsyncEngineArgs(
        model=str(model),
        served_model_name=[launch.published_name],
        dtype="float16",
        block_size=launch.block_size,
        tensor_parallel_size=binding.ranks,
        data_parallel_size=1,
        pipeline_parallel_size=1,
        distributed_executor_backend="mp",
        max_model_len=launch.model_tokens,
        max_num_seqs=2,
        gpu_memory_utilization=launch.accelerator_memory_fraction,
        enforce_eager=True,
        attention_backend=AttentionBackendEnum.TRITON_ATTN,
        disable_hybrid_kv_cache_manager=True,
        enable_prefix_caching=False,
        kv_transfer_config=transfer,
    )


@asynccontextmanager
async def managed_vllm033_prefill(
    launch: PrefillLaunch, binding: Binding, path, launch_uid
):
    """Run the real managed Prefill frontend with no inference listener.

    Call from the explicitly managed engine process. Caller resolves the
    existing local model, epoch-fenced daemon and deployment-private mount.
    This is not a public CLI; stock launcher control flow stays unchanged.
    """
    from vllm.usage.usage_lib import UsageContext
    from vllm.v1.engine.async_llm import AsyncLLM

    args = engine_args(launch, binding)
    config = args.create_engine_config(UsageContext.ENGINE_CONTEXT)

    def ordinary_async_frontend(vllm_config):
        return AsyncLLM.from_vllm_config(
            vllm_config,
            usage_context=UsageContext.ENGINE_CONTEXT,
            enable_log_requests=False,
        )

    async with install_managed_frontend(
        binding,
        path,
        launch_uid,
        config,
        ordinary_async_frontend,
    ) as service:
        yield service
