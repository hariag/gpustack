from inspect import signature
from importlib.metadata import version
from vllm.v1.engine.async_llm import AsyncLLM
from vllm.v1.engine.output_processor import RequestOutputCollector
from lmcache.integration.vllm.lmcache_mp_connector import LMCacheMPConnector
from lmcache.integration.vllm.vllm_multi_process_adapter import LMCacheMPWorkerAdapter
from vllm.distributed.kv_transfer.kv_connector.factory import KVConnectorFactory
from gpustack.native_prefill.local_control import LocalEngineControl
from gpustack.native_prefill.vllm033_owner import VLLM033Owner, CLAIM_KEY
from gpustack.native_prefill.registered_lmcache058 import (
    register_local_connector,
    RegisteredLMCacheOwner,
)
from gpustack.prefill_owner_runtime import Binding

b = Binding(1, 1, 1, 0, 1, 1, "group", "spec", "fixture-epoch", 1)
control = LocalEngineControl(b)
register_local_connector(control, b)
assert "GPUStackNativeOwnerV1" in KVConnectorFactory._registry
assert issubclass(RegisteredLMCacheOwner, LMCacheMPConnector)
params = VLLM033Owner.create(object(), control).sampling_factory(
    "local-cpu-fixture-capability"
)
assert (
    params.n == 1
    and params.max_tokens == 1
    and params.extra_args["kv_transfer_params"][CLAIM_KEY]
)
assert list(signature(AsyncLLM.add_request).parameters)[1:4] == [
    "request_id",
    "prompt",
    "params",
]
assert "internal" in signature(AsyncLLM.abort).parameters
assert "request_id" in signature(RequestOutputCollector).parameters
assert list(signature(LMCacheMPWorkerAdapter.submit_retrieve_request).parameters)[
    1:4
] == ["request_id", "op", "event"]
print(
    "ACTUAL_IMPORT_AND_CONNECTOR_REGISTRATION_OK", version("vllm"), version("lmcache")
)
