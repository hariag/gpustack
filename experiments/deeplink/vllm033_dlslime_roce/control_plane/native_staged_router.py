"""Private no-SSH admission adapter for the operator's local reviewed pair."""
from hashlib import sha256
from ipaddress import ip_address
import json
from urllib.parse import urlsplit

from dlrouter.backends.pd.selection import PDPair
from dlrouter.backends.vllm.backend import VLLMBackend

from worker_dlrouter_stage import AdmittedRequest
from session_ledger import require


def endpoint(value):
    parsed=urlsplit(value)
    require(parsed.scheme=="http" and parsed.hostname=="127.0.0.1"
            and ip_address(parsed.hostname).is_loopback and type(parsed.port) is int
            and 1<=parsed.port<=65535 and not (parsed.path or parsed.query or parsed.fragment
                                              or parsed.username or parsed.password)
            and value==f"http://127.0.0.1:{parsed.port}",
            "private staged API must have an exact loopback endpoint")
    return value


class RequestDrain:
    """A failed/aborted HTTP transport never implies model-side quiescence."""
    def __init__(self, attempt_stopped):
        self._stopped=attempt_stopped
        self._inflight=set()

    def entering(self, instance_id, restart_count, request_id):
        key=(instance_id,restart_count,request_id)
        require(key not in self._inflight,"duplicate live Worker request")
        self._inflight.add(key)

    def complete(self, instance_id, restart_count, request_id):
        self._inflight.discard((instance_id,restart_count,request_id))

    def quiescent(self, instance_id, restart_count, request_id):
        key=(instance_id,restart_count,request_id)
        if key not in self._inflight:
            return True
        if self._stopped(instance_id,restart_count):
            self._inflight.discard(key)
            return True
        return False


class ManagedBW150LocalBackend(VLLMBackend):
    """Use DLRouter's exact stage executor and forwarder, with private admission before P."""
    def __init__(self, *, coordinator, pair, model, layout_sha256, model_tree_sha256,
                 source_attempt, sink_attempt, drain):
        self._lab_pair=PDPair(endpoint(pair.prefill_url),endpoint(pair.decode_url))
        self._lab_model=model
        self._lab_layout=layout_sha256
        self._lab_tree=model_tree_sha256
        require(self._lab_pair.prefill_url!=self._lab_pair.decode_url
                and source_attempt[0]!=sink_attempt[0],"split role identities must differ")
        self._lab_roles={self._lab_pair.prefill_url:source_attempt,self._lab_pair.decode_url:sink_attempt}
        self._lab_drain=drain
        self._lab_coordinator=coordinator
        super().__init__(pd_config=VLLMBackend.parse_config(prefill_urls=pair.prefill_url,
                         decode_urls=pair.decode_url),stage_coordinator=coordinator,
                         stage_tenant="local-lab")

    def _admit(self, node_url, payload, request_id):
        require(node_url in self._lab_roles and payload.get("model")==self._lab_model,
                "request does not belong to the reviewed role pair")
        if node_url==self._lab_pair.prefill_url:
            token_ids=payload["prompt"]
            require(type(token_ids) is list and len(token_ids) in (49,65) and
                    all(type(t) is int and t>=0 for t in token_ids),"unsupported staged prompt length")
            self._lab_coordinator.reserve(self._lab_pair,AdmittedRequest(
                request_id,"local-lab",request_id,
                sha256(json.dumps(token_ids[:-1],separators=(",",":")).encode()).hexdigest(),
                len(token_ids)-1,self._lab_layout,self._lab_tree))
        return self._lab_roles[node_url]

    async def forward_staged_request(self, node_url, request_data, request_id):
        identity=self._admit(node_url,request_data,request_id)
        self._lab_drain.entering(*identity,request_id)
        result=await super().forward_staged_request(node_url,request_data,request_id)
        self._lab_drain.complete(*identity,request_id)
        return result

def bind_verified_local_router(profile,source_row,sink_row,layout_sha256,*,drain):
    """Build private runtime routing only from the two currently assigned instances."""
    from gpustack.schemas.models import ModelInstanceStateEnum as State
    from worker_dlrouter_stage import SameWorkerStageCoordinator

    require(source_row.state==sink_row.state==State.RUNNING
            and source_row.role=="prefill" and sink_row.role=="decode"
            and source_row.worker_ip==sink_row.worker_ip=="127.0.0.1"
            and source_row.model_name==sink_row.model_name
            and source_row.id!=sink_row.id,"roles are not ready under the verified local assignment")
    p=(source_row.id,source_row.restart_count or 0)
    d=(sink_row.id,sink_row.restart_count or 0)
    pair=PDPair(endpoint(f"http://127.0.0.1:{source_row.port}"),
                endpoint(f"http://127.0.0.1:{sink_row.port}"))
    source=profile.sidecar_for_running_attempt(*p)
    sink=profile.sidecar_for_running_attempt(*d)
    coordinator=SameWorkerStageCoordinator(pair=pair,source=source,sink=sink)
    return ManagedBW150LocalBackend(coordinator=coordinator,pair=pair,model=source_row.model_name,
                                  layout_sha256=layout_sha256,model_tree_sha256=source.runtime.model_tree_sha256,
                                  source_attempt=p,sink_attempt=d,drain=drain),coordinator
