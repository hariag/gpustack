"""vLLM 0.33 isolated Decode load gate for already-arrived DLSlime packets.

Not a network service. Normal callers must be admitted by a trusted gateway;
only the lab transfer sidecar can write the input directory.
"""
from dataclasses import dataclass
from pathlib import Path
import re
from time import time_ns

from kv_tensor import TensorCodec
from kv_wire import Layout, Offer, digest, full_prefix, need
from vllm.distributed.kv_transfer.kv_connector.v1.base import (
    KVConnectorBase_V1, KVConnectorMetadata, KVConnectorTransferResults,
)

@dataclass
class LoadJob:
    request_id: str
    offer: Offer | None
    ids: tuple[int, ...]

@dataclass
class LoadMeta(KVConnectorMetadata):
    jobs: tuple[LoadJob, ...]

class DLSlimeDecodeStage(KVConnectorBase_V1):
    def __init__(self, vllm_config, role, kv_cache_config):
        super().__init__(vllm_config, role, kv_cache_config)
        cfg = self._kv_transfer_config.kv_connector_extra_config
        need(cfg.get("allow_isolated_stage") is True, "isolated stage opt-in required")
        need(self._kv_transfer_config.is_kv_consumer and not self._kv_transfer_config.is_kv_producer, "consumer only")
        need(self._kv_transfer_config.kv_load_failure_policy == "fail", "fail-closed only")
        need(len(kv_cache_config.kv_cache_groups) == 1, "one dense group required")
        group = kv_cache_config.kv_cache_groups[0]
        spec = group.kv_cache_spec
        need(spec.__class__.__name__ == "FullAttentionSpec", "dense attention only")
        parallel = vllm_config.parallel_config
        need(parallel.tensor_parallel_size == parallel.pipeline_parallel_size == parallel.data_parallel_size == 1, "single GPU only")
        need(not vllm_config.cache_config.enable_prefix_caching, "turn off local prefix cache for the lab")
        self._path = Path(cfg["stage_dir"])
        need(self._path.is_absolute() and self._path.is_dir(), "invalid stage location")
        self._generation = cfg["generation"]
        self._layout = Layout(cfg["model_fingerprint"], spec.block_size, spec.num_kv_heads,
                              spec.head_size, str(spec.dtype).split(".")[-1], tuple(sorted(group.layer_names)))
        self._jobs = {}
        self._plans = {}
        self._finished = set()
        self._failed = set()
        self._codec = None

    def register_kv_caches(self, kv_caches):
        self._codec = TensorCodec(self._layout, kv_caches, block_axis=0, physical_format="triton_bht2d")

    def get_num_new_matched_tokens(self, request, num_computed_tokens):
        params = request.kv_transfer_params or {}
        if not params.get("do_remote_prefill") or num_computed_tokens or not request.prompt_token_ids:
            # Only explicitly routed lab decode requests are eligible. The
            # lab gateway must reject malformed/no-payload admission separately.
            return 0, False
        eligible = full_prefix(request.num_prompt_tokens, self._layout.block_size)
        if not eligible:
            return 0, False
        try:
            offer = Offer(**params["dlslime_stage_offer"])
            need(type(offer.attempt) is str and re.fullmatch("[0-9a-f]{32}", offer.attempt), "bad attempt")
            need(offer.attempt == params["dlslime_attempt"], "wrong attempt")
            offer.validate(self._layout, attempt=params["dlslime_attempt"], tenant="local-lab",
                           generation=self._generation, prompt_fingerprint=digest(request.prompt_token_ids[:offer.tokens]),
                           prompt_tokens=request.num_prompt_tokens, now_ns=time_ns())
            self._plans[request.request_id] = offer
            return offer.tokens, True
        except (KeyError, TypeError, ValueError):
            self._plans[request.request_id] = None
            return self._layout.block_size, True

    def update_state_after_alloc(self, request, blocks, num_external_tokens):
        if not num_external_tokens:
            return
        offer = self._plans.pop(request.request_id, None)
        ids = blocks.get_block_ids()
        need(len(ids) == 1, "one dense group required")
        self._jobs[request.request_id] = LoadJob(request.request_id, offer,
            tuple(ids[0][:num_external_tokens//self._layout.block_size]))

    def build_connector_meta(self, scheduler_output):
        jobs = tuple(self._jobs.values())
        self._jobs.clear()
        return LoadMeta(jobs)

    def start_load_kv(self, forward_context, **kwargs):
        if not self.has_connector_metadata():
            return
        meta = self._get_connector_metadata()
        need(isinstance(meta, LoadMeta), "invalid experiment metadata")
        for job in meta.jobs:
            try:
                offer = job.offer
                need(offer is not None and time_ns() < offer.expires_ns, "invalid or expired transfer")
                path = self._path / (offer.attempt + ".kv")
                with path.open("rb") as f:
                    payload = f.read(offer.nbytes + 1)
                need(self._codec is not None, "no registered model KV pages")
                self._codec.load(offer, payload, job.ids)
                print("DLSLIME_REAL_DECODE_LOAD", offer.tokens, len(payload), offer.payload_sha256, flush=True)
            except (OSError, ValueError, RuntimeError):
                self._failed.add(job.request_id)
            self._finished.add(job.request_id)

    def wait_for_layer_load(self, layer_name):
        return None

    def save_kv_layer(self, layer_name, kv_layer, attn_metadata, **kwargs):
        return None

    def wait_for_save(self):
        return None

    def get_transfer_results(self, finished_req_ids):
        result = KVConnectorTransferResults(finished_recving=self._finished, failed_recving=self._failed)
        self._finished = set()
        self._failed = set()
        return result

    def request_finished(self, request, block_ids):
        self._plans.pop(request.request_id, None)
        return False, None
