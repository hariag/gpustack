"""Same-Worker adapter to DLRouter's experimental StageCoordinator protocol.

No listener, HTTP fetch or SSH is implemented here. Request admission and
endpoint discovery remain in GPUStack's normal trusted Worker/Server path.
"""
import asyncio
from dataclasses import asdict, dataclass
import logging
import re
from time import monotonic, time_ns

from dlrouter.backends.pd.selection import PDPair
from dlrouter.backends.vllm.dlslime_stage import StageOffer, StageReceipt

from session_ledger import Bound, Role, canonical, require

_LOG=logging.getLogger(__name__)


@dataclass(frozen=True)
class AdmittedRequest:
    request_id: str
    tenant: str
    attempt: str
    prompt_sha256: str
    tokens: int
    layout_sha256: str
    model_tree_sha256: str


@dataclass
class _Live:
    request: AdmittedRequest
    deadline: float
    phase: str = "reserved"


class SameWorkerStageCoordinator:
    """Worker-owned adapter; call reserve before the managed request enters Prefill.

    A trusted adapter from the inference path must supply same-request
    admission and actual registered layout. Scope is intentionally one pair
    on one Worker. Call reap routinely and on cancellation/workload stop.
    """
    def __init__(self, *, pair: PDPair, source, sink, clock=monotonic, wall=time_ns):
        p,d=source.runtime,sink.runtime
        a,b=p.assignment,d.assignment
        require(a.role is Role.SOURCE and b.role is Role.SINK and a.worker_id==b.worker_id
                and a.assignment_id!=b.assignment_id and p.workload_id!=d.workload_id
                and p.accelerator_id!=d.accelerator_id and a.deployment_id==b.deployment_id
                and a.artifact_sha256==b.artifact_sha256 and p.model_tree_sha256==d.model_tree_sha256,
                "pair must be the reviewed same-Worker split runtime")
        require(pair.prefill_url!=pair.decode_url,"role endpoints must differ")
        self._pair,self._p,self._d=pair,source,sink
        self._clock,self._wall=clock,wall
        self._live={}
        self._closed=False

    def reserve(self, pair: PDPair, request: AdmittedRequest, *, ttl=20):
        require(not self._closed and pair==self._pair, "unassigned or closed route pair")
        require(type(request.request_id) is str and bool(request.request_id)
                and type(request.tenant) is str and bool(re.fullmatch(r"[A-Za-z0-9_.:/+-]{1,128}",request.tenant))
                and all(type(v) is str and re.fullmatch(r"[a-f0-9]{64}",v) for v in (
                    request.prompt_sha256, request.layout_sha256, request.model_tree_sha256))
                and type(request.tokens) is int and request.tokens in (48,64)
                and request.model_tree_sha256==self._p.runtime.model_tree_sha256
                and type(ttl) in (float,int) and 0<ttl<=30
                and request.attempt not in self._live
                and not any((x.request.tenant,x.request.request_id)==(request.tenant,request.request_id)
                            for x in self._live.values()),
                "invalid, duplicate, or mismatched authenticated inference request")
        self._p.open(request.attempt,ttl)
        try:
            self._d.open(request.attempt,ttl)
        except BaseException:
            if not self._p.finish(request.attempt):
                self._live[request.attempt]=_Live(request,self._clock(),"stopping")
            raise
        self._live[request.attempt]=_Live(request,self._clock()+ttl)

    async def stage(self, pair: PDPair, offer: StageOffer) -> tuple[StageReceipt,StageReceipt]:
        require(not self._closed and pair==self._pair, "unassigned or closed route pair")
        item=self._live.get(offer.attempt)
        require(item is not None and item.phase=="reserved", "attempt was not admitted before Prefill")
        request=item.request
        require((offer.tenant,offer.prompt_fingerprint,offer.layout_fingerprint,offer.tokens)
                ==(request.tenant,request.prompt_sha256,request.layout_sha256,request.tokens)
                and offer.generation==self._p.runtime.assignment.generation
                and self._wall()<offer.expires_ns<=self._wall()+30_000_000_000
                and offer.nbytes=={48:5_505_024,64:7_340_032}[request.tokens],
                "Prefill manifest does not match authorized request")
        item.phase="transferring"

        def alive():
            return (not self._closed and item.phase=="transferring"
                    and self._clock()<item.deadline and self._wall()<offer.expires_ns)

        async def wait(fn):
            while alive():
                value=fn()
                if value is not None:
                    return value
                await asyncio.sleep(.01)
            raise TimeoutError("Worker transfer lease expired or stopped")

        try:
            p,d=await asyncio.gather(wait(lambda:self._p.descriptor(offer.attempt)),
                                     wait(lambda:self._d.descriptor(offer.attempt)))
            self._p.connect(offer.attempt,d)
            self._d.connect(offer.attempt,p)
            pair_p,pair_d=await asyncio.gather(wait(lambda:self._p.ready(offer.attempt)),
                                               wait(lambda:self._d.ready(offer.attempt)))
            require(pair_p==pair_d and alive(),"not one current connected pair")
            wire=Bound(offer.attempt,pair_p,offer.payload_sha256,offer.nbytes)
            self._p.submit(wire);self._d.submit(wire)
            self._d.allow_receive(wire)
            self._p.allow_send(await wait(lambda:self._d.sink_arm(wire)))
            p_result,d_result=await asyncio.gather(wait(lambda:self._p.receipt(wire)),
                                                   wait(lambda:self._d.receipt(wire)))
            require(p_result==d_result==wire and alive(),"incomplete verified delivery")
            pair_receipt=canonical({"wire":asdict(wire),"request":asdict(request),
                "source":asdict(self._p.runtime),"sink":asdict(self._d.runtime)})
            item.phase="staged"
            _LOG.info("STAGED_DLSLIME_BOTH_RECEIPTS request_sha256=%s peer_receipt_sha256=%s "
                      "payload_sha256=%s bytes=%d tokens=%d",
                      canonical({"attempt":wire.attempt,"request_id":request.request_id}),
                      pair_receipt,wire.payload_sha256,wire.nbytes,request.tokens)
            return (StageReceipt(pair.prefill_url,pair_receipt,wire.attempt,wire.payload_sha256,wire.nbytes),
                    StageReceipt(pair.decode_url,pair_receipt,wire.attempt,wire.payload_sha256,wire.nbytes))
        except BaseException as exc:
            _LOG.warning("STAGED_DLSLIME_DENIED request_sha256=%s error_type=%s",
                         canonical({"attempt":offer.attempt,"request_id":request.request_id}),type(exc).__name__)
            self._finish(offer.attempt)
            raise

    async def finish(self, pair: PDPair, attempt: str) -> None:
        require(pair==self._pair, "unassigned route pair")
        self._finish(attempt)

    def _finish(self, attempt):
        item=self._live.get(attempt)
        if item is None:
            return
        item.phase="stopping"
        p=self._p.finish(attempt)
        d=self._d.finish(attempt)
        if p and d: del self._live[attempt]

    def reap(self):
        for attempt,item in list(self._live.items()):
            if item.phase=="stopping" or self._clock()>=item.deadline:
                self._finish(attempt)
        return tuple(k for k,v in self._live.items() if v.phase=="stopping")

    def close(self):
        """Stop new admissions and release only attempts the model has drained."""
        self._closed=True
        for attempt in tuple(self._live):
            self._finish(attempt)
        return tuple(self._live)
