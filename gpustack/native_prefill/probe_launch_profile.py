from pathlib import Path
from gpustack.prefill_owner_runtime import Binding
from gpustack.native_prefill.launch033 import PrefillLaunch, engine_args
profile = PrefillLaunch(Path("/models/qwen"),"dot-private-managed",16755)
binding = Binding(1, 2, 3, 0, 4, 5, "group", "live", "probe-epoch", 1)
args = engine_args(profile, binding)
assert args.model == "/models/qwen"
assert args.distributed_executor_backend == "mp" and args.tensor_parallel_size == 1
assert not args.enable_prefix_caching and args.disable_hybrid_kv_cache_manager
parts = args.kv_transfer_config.kv_connector_extra_config["connectors"]
assert parts[0]["kv_connector"] == "GPUStackNativeOwnerV1"
assert parts[0]["kv_connector_extra_config"]["lmcache.mp.port"] == 16755
assert parts[1]["kv_connector"] == "NixlConnector" and parts[1]["kv_buffer_device"] == "cpu"
print("ACTUAL_VLLM033_TYPED_MANAGED_PREFILL_PROFILE_OK")
