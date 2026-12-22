"""CPU-only availability probe; this is not evidence of live CUDA or KV events."""

from importlib import import_module, metadata, util
import json
from pathlib import Path


if __name__ == "__main__":
    forbidden = ("nvidia", "kfd", "dri", "infiniband")
    assert not any(path.name.startswith(forbidden) for path in Path("/dev").iterdir())
    connector = import_module(
        "vllm.distributed.kv_transfer.kv_connector.v1.nixl.connector"
    )
    assert connector.NixlConnector.__module__ == connector.__name__
    versions = {}
    for name in ("vllm", "nixl", "lmcache", "torch"):
        assert import_module(name).__spec__ is not None
        versions[name] = metadata.version(name)
    print(json.dumps({
        "cuda_build": import_module("torch").version.cuda,
        "connector": connector.NixlConnector.__name__,
        "versions": versions, "gpu_or_rdma_visible": False,
        "kv_events_module_available": util.find_spec("vllm.distributed.kv_events") is not None,
        "legacy_core_module_available": util.find_spec("vllm._C") is not None,
    }, sort_keys=True))
