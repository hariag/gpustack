"""One-request vLLM V1 Prefill export for a local opt-in model lab only.

The immutable file is current Worker-produced KV, not a transport or a
Decode connector. No external tokens are ever claimed here.
"""
from dataclasses import asdict, dataclass
from pathlib import Path
import json
import re
from time import time_ns

from kv_tensor import TensorCodec
from kv_wire import Layout, Offer, checksum, digest, full_prefix, need
from vllm.distributed.kv_transfer.kv_connector.v1.base import KVConnectorBase_V1, KVConnectorMetadata

@dataclass
class PrefixJob:
    request_id: str
    block_ids: list[int]
    attempt: str
    tenant: str
    prefix_hash: str
    count: int

@dataclass
class StageMeta(KVConnectorMetadata):
    jobs: tuple[PrefixJob, ...]

def request_identity(req):
    params = req.kv_transfer_params or {}
    attempt = params.get("dlslime_attempt")
    if not params.get("do_remote_decode") or type(attempt) is not str or not re.fullmatch("[0-9a-f]{32}", attempt):
        return None
    if not req.prompt_token_ids or req.num_prompt_tokens != len(req.prompt_token_ids):
        return None
    return attempt, "local-lab"

class DLSlimePrefillStage(KVConnectorBase_V1):
    def __init__(self, vllm_config, role, kv_cache_config):
        super().__init__(vllm_config, role, kv_cache_config)
        cfg = self._kv_transfer_config.kv_connector_extra_config
        need(cfg.get("allow_isolated_stage") is True, "isolated stage opt-in required")
        need(self._kv_transfer_config.is_kv_producer and not self._kv_transfer_config.is_kv_consumer, "producer only")
        self._path = Path(cfg["stage_dir"])
        need(self._path.is_absolute() and self._path.is_dir(), "invalid stage location")
        need(len(kv_cache_config.kv_cache_groups) == 1, "one dense group required")
        spec = kv_cache_config.kv_cache_groups[0].kv_cache_spec
        need(spec.__class__.__name__ == "FullAttentionSpec", "dense attention only")
        parallel = vllm_config.parallel_config
        need(parallel.tensor_parallel_size == parallel.pipeline_parallel_size == parallel.data_parallel_size == 1, "single GPU only")
        need(not vllm_config.cache_config.enable_prefix_caching, "turn off local prefix cache for the lab")
        self._config = cfg
        self._block_size = spec.block_size
        self._requests = {}
        self._codec = None

    @property
    def requires_kv_delivery(self):
        # This module commits a synchronous host copy, not a worker-to-worker handoff.
        return False

    def register_kv_caches(self, kv_caches):
        group = self._kv_cache_config.kv_cache_groups[0]
        spec = group.kv_cache_spec
        layout = Layout(self._config["model_fingerprint"], spec.block_size, spec.num_kv_heads,
                        spec.head_size, str(spec.dtype).split(".")[-1], tuple(sorted(kv_caches)))
        self._layout = layout
        self._codec = TensorCodec(layout, kv_caches, block_axis=0, physical_format="triton_bht2d")

    def start_load_kv(self, forward_context, **kwargs):
        return None

    def wait_for_layer_load(self, layer_name):
        return None

    def save_kv_layer(self, layer_name, kv_layer, attn_metadata, **kwargs):
        return None

    def wait_for_save(self):
        if not self.has_connector_metadata():
            return
        meta = self._get_connector_metadata()
        need(isinstance(meta, StageMeta), "invalid experiment metadata")
        for job in meta.jobs:
            need(self._codec is not None, "no registered model KV pages")
            payload = bytes(self._codec.pack(job.block_ids))
            o = Offer(1, job.attempt, job.tenant, self._config["generation"], job.prefix_hash,
                      self._layout.fingerprint, job.count, len(payload), checksum(payload), time_ns()+20_000_000_000)
            content = self._path / (job.attempt + ".kv")
            manifest = self._path / (job.attempt + ".json")
            with content.open("xb") as f:
                f.write(payload)
            temp = manifest.with_suffix(".json.tmp")
            with temp.open("x") as f:
                json.dump(asdict(o), f, sort_keys=True)
            temp.replace(manifest)
            print("DLSLIME_REAL_PREFILL_KV_STAGE", job.count, len(payload), o.payload_sha256, flush=True)

    def get_num_new_matched_tokens(self, request, num_computed_tokens):
        return (0, False)

    def update_state_after_alloc(self, request, blocks, num_external_tokens):
        if num_external_tokens:
            raise AssertionError("Producer stage cannot import remote KV")
        identity = request_identity(request)
        if identity:
            count = full_prefix(request.num_prompt_tokens, self._block_size)
            if count:
                attempt, tenant = identity
                self._requests[request.request_id] = (
                    attempt, tenant, digest(request.prompt_token_ids[:count]), count, request.num_prompt_tokens)

    def build_connector_meta(self, scheduler_output):
        jobs = []
        for req in scheduler_output.scheduled_new_reqs:
            item = self._requests.pop(req.req_id, None)
            if item is None:
                continue
            attempt, tenant, prefix_hash, count, total = item
            if (req.num_computed_tokens != 0 or len(req.block_ids) != 1 or
                    scheduler_output.num_scheduled_tokens.get(req.req_id, 0) < total):
                # Chunked or recycled request: no staged output may be published.
                continue
            blocks = req.block_ids[0][:count//self._block_size]
            if len(blocks) == count//self._block_size:
                jobs.append(PrefixJob(req.req_id, list(blocks), attempt, tenant, prefix_hash, count))
        return StageMeta(tuple(jobs))

    def request_finished(self, request, block_ids):
        self._requests.pop(request.request_id, None)
        identity = request_identity(request)
        if not identity:
            return False, None
        manifest = self._path / (identity[0] + ".json")
        if not manifest.is_file():
            return False, None
        return False, {"dlslime_stage_offer": json.loads(manifest.read_text())}
