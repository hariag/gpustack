"""Read-only vLLM V1 connector ABI probe. Does not claim any external tokens."""
from dataclasses import dataclass
import json
from vllm.distributed.kv_transfer.kv_connector.v1.base import KVConnectorBase_V1, KVConnectorMetadata

@dataclass
class EmptyMetadata(KVConnectorMetadata):
    pass

class DLSlimeLayoutObserver(KVConnectorBase_V1):
    @property
    def requires_kv_delivery(self):
        return False

    def register_kv_caches(self, kv_caches):
        configs = []
        for name, tensor in sorted(kv_caches.items()):
            configs.append({
                "layer": name,
                "shape": list(tensor.shape),
                "strides": list(tensor.stride()),
                "hash_layout_type": type(tensor).__name__,
                "dtype": str(tensor.dtype),
                "device_type": tensor.device.type,
                "element_size": tensor.element_size(),
            })
        groups = [{k: str(getattr(g.kv_cache_spec, k, None)) for k in
                   ("block_size", "num_kv_heads", "head_size", "head_size_v", "dtype")}
                  for g in self._kv_cache_config.kv_cache_groups]
        print("DLSLIME_VLLM_V1_HARDWARE_LAYOUT " + json.dumps(
            {"connector":type(self).__name__, "groups":groups, "tensors":configs}, sort_keys=True), flush=True)

    def start_load_kv(self, forward_context, **kwargs):
        return None
    def wait_for_layer_load(self, layer_name):
        return None
    def save_kv_layer(self, layer_name, kv_layer, attn_metadata, **kwargs):
        return None
    def wait_for_save(self):
        return None
    def get_num_new_matched_tokens(self, request, num_computed_tokens):
        return (0, False)
    def update_state_after_alloc(self, request, blocks, num_external_tokens):
        if num_external_tokens:
            raise AssertionError("Layout observer forbids KV transfer")
    def build_connector_meta(self, scheduler_output):
        return EmptyMetadata()
