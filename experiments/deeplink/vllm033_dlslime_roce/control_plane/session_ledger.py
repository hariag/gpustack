"""Reference transport-session ledger; no network, auth or Worker endpoint implementation."""
from dataclasses import asdict, dataclass, field
from enum import Enum
from hashlib import sha256
import json
import re
from threading import RLock
from time import monotonic_ns

_HEX = re.compile(r"[0-9a-f]{64}\Z")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,127}\Z")
_MAX_WIRE = 128 * (1 << 20)

def require(test, why):
    if not test:
        raise ValueError(why)

def canonical(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()

class Role(str, Enum):
    SOURCE="source"
    SINK="sink"

class Phase(str, Enum):
    PREPARING="preparing"
    CONNECTING="connecting"
    PAIR_READY="pair_ready"
    ARMED="armed"
    STAGED="staged"
    DELIVERING="delivering"
    STOPPING="stopping"
    REAPED="reaped"

class Stop(str, Enum):
    COMPLETE="complete"
    CANCELLED="cancelled"
    EXPIRED="expired"
    WORKER_FAILED="worker_failed"
    DECODE_FAILED="decode_failed"

class Quiescence(str, Enum):
    NEVER_STARTED="never_started"
    NATIVE_DRAINED="native_drained"
    PROCESS_REAPED="process_reaped"

@dataclass(frozen=True)
class Worker:
    role: Role
    worker_id: str
    assignment_id: str
    generation: str
    deployment_id: str
    artifact_sha256: str

    def validate(self):
        require(isinstance(self.role,Role), "invalid worker role")
        require(all(type(x) is str and _ID.fullmatch(x) for x in
            (self.worker_id,self.assignment_id,self.generation,self.deployment_id)), "invalid worker identity")
        require(type(self.artifact_sha256) is str and _HEX.fullmatch(self.artifact_sha256), "invalid immutable artifact")

@dataclass(frozen=True)
class Offer:
    attempt: str
    request_id: str
    tenant: str
    deployment_id: str
    model_sha256: str
    layout_sha256: str
    prompt_sha256: str
    payload_sha256: str
    nbytes: int
    tokens: int

    def validate(self):
        require(type(self.attempt) is str and re.fullmatch(r"[0-9a-f]{32}",self.attempt), "invalid attempt")
        require(all(type(x) is str and _ID.fullmatch(x) for x in
             (self.request_id,self.tenant,self.deployment_id)), "invalid request identity")
        require(all(type(x) is str and _HEX.fullmatch(x) for x in
            (self.model_sha256,self.layout_sha256,self.prompt_sha256,self.payload_sha256)), "invalid wire identity")
        require(type(self.nbytes) is int and 0 < self.nbytes <= _MAX_WIRE, "invalid size")
        require(type(self.tokens) is int and 0 < self.tokens <= 4096, "invalid token count")

@dataclass(frozen=True)
class Bound:
    attempt: str
    pair_sha256: str
    payload_sha256: str
    nbytes: int

@dataclass
class _Session:
    offer: Offer
    source: Worker
    sink: Worker
    deadline_ns: int
    phase: Phase=Phase.PREPARING
    descriptors: dict=field(default_factory=dict)
    connected: set=field(default_factory=set)
    receipts: set=field(default_factory=set)
    reaped: set=field(default_factory=set)
    pair_sha256: str|None=None
    reason: Stop|None=None

class TransportLedger:
    """Caller binds actor to an authenticated latest Worker assignment before reporting.

    All state is process-local and ephemeral; production recovery/tombstones need
    a durable authority. Descriptor secrets and payload bytes never enter this ledger.
    """
    def __init__(self, clock=monotonic_ns, max_live=8, max_history=1024):
        self._clock=clock
        self._max_live=max_live
        self._max_history=max_history
        self._sessions={}
        self._lock=RLock()

    def open(self, offer, source, sink, ttl_ns):
        offer.validate()
        source.validate(); sink.validate()
        require(source.role is Role.SOURCE and sink.role is Role.SINK, "wrong role pair")
        require(source.deployment_id==sink.deployment_id==offer.deployment_id, "different deployment")
        require((source.worker_id,source.assignment_id)!=(sink.worker_id,sink.assignment_id), "same assignment")
        require(type(ttl_ns) is int and 0<ttl_ns<=30_000_000_000, "unbounded lease")
        with self._lock:
            require(offer.attempt not in self._sessions, "reused attempt")
            require(len(self._sessions)<self._max_history, "tombstone capacity")
            live=[s for s in self._sessions.values() if s.phase is not Phase.REAPED]
            require(len(live)<self._max_live, "live session capacity")
            require(all(s.offer.request_id!=offer.request_id or s.offer.tenant!=offer.tenant for s in live),
                    "logical request already has a session")
            s=_Session(offer,source,sink,self._clock()+ttl_ns)
            self._sessions[offer.attempt]=s

    def _get(self, attempt):
        require(attempt in self._sessions, "unknown attempt")
        s=self._sessions[attempt]
        if s.phase not in (Phase.STOPPING,Phase.REAPED) and self._clock()>=s.deadline_ns:
            s.reason=Stop.EXPIRED
            s.phase=Phase.STOPPING
        return s

    @staticmethod
    def _actor(s,actor):
        require(actor==s.source or actor==s.sink, "stale or unauthorized Worker assignment")
        return actor.role

    @staticmethod
    def _bound(s):
        require(s.pair_sha256 is not None, "unbound pair")
        return Bound(s.offer.attempt,s.pair_sha256,s.offer.payload_sha256,s.offer.nbytes)

    def prepared(self, attempt, actor, descriptor_sha256):
        require(type(descriptor_sha256) is str and _HEX.fullmatch(descriptor_sha256), "invalid descriptor")
        with self._lock:
            s=self._get(attempt); role=self._actor(s,actor)
            require(s.phase is Phase.PREPARING and role not in s.descriptors, "prepare not expected")
            s.descriptors[role]=descriptor_sha256
            if len(s.descriptors)==2:
                s.pair_sha256=canonical({"offer":asdict(s.offer),"source":asdict(s.source),"sink":asdict(s.sink),
                                       "source_descriptor":s.descriptors[Role.SOURCE],
                                       "sink_descriptor":s.descriptors[Role.SINK]})
                s.phase=Phase.CONNECTING
                return self._bound(s)
            return None

    def connected(self, actor, bound):
        with self._lock:
            s=self._get(bound.attempt); role=self._actor(s,actor)
            require(s.phase is Phase.CONNECTING and bound==self._bound(s), "incorrect pair or connection phase")
            s.connected.add(role)
            if len(s.connected)==2:
                s.phase=Phase.PAIR_READY

    def arm_receive(self, actor, bound):
        with self._lock:
            s=self._get(bound.attempt); role=self._actor(s,actor)
            require(role is Role.SINK and s.phase is Phase.PAIR_READY and bound==self._bound(s),
                    "sink cannot arm before both current endpoints connect")
            s.phase=Phase.ARMED

    def complete_side(self, actor, bound):
        with self._lock:
            s=self._get(bound.attempt); role=self._actor(s,actor)
            require(s.phase is Phase.ARMED and bound==self._bound(s), "transfer completion not authorized")
            s.receipts.add(role)
            if len(s.receipts)==2:
                s.phase=Phase.STAGED

    def claim_decode(self, actor, bound):
        with self._lock:
            s=self._get(bound.attempt); role=self._actor(s,actor)
            require(role is Role.SINK and s.phase is Phase.STAGED and bound==self._bound(s),
                    "decode may only take two verified current receipts once")
            s.phase=Phase.DELIVERING

    def decode_finished(self, actor, bound, external_tokens):
        with self._lock:
            s=self._get(bound.attempt); role=self._actor(s,actor)
            require(role is Role.SINK and s.phase is Phase.DELIVERING and bound==self._bound(s),
                    "no outstanding authorized decode")
            s.reason=Stop.COMPLETE if type(external_tokens) is int and external_tokens==s.offer.tokens else Stop.DECODE_FAILED
            s.phase=Phase.STOPPING
            return s.reason

    def worker_failed(self, attempt, actor):
        with self._lock:
            s=self._get(attempt); self._actor(s,actor)
            if s.phase not in (Phase.STOPPING,Phase.REAPED):
                s.phase=Phase.STOPPING
                s.reason=Stop.WORKER_FAILED

    def cancel(self, attempt):
        # Trusted controller operation, never an unauthenticated client endpoint.
        with self._lock:
            s=self._get(attempt)
            if s.phase not in (Phase.STOPPING,Phase.REAPED):
                s.reason=Stop.CANCELLED
                s.phase=Phase.STOPPING

    def reclaimed(self, attempt, actor, proof):
        with self._lock:
            s=self._get(attempt); role=self._actor(s,actor)
            require(s.phase is Phase.STOPPING and isinstance(proof,Quiescence), "no pending reap or invalid proof")
            require(proof is not Quiescence.NEVER_STARTED or role not in s.descriptors,
                    "a prepared side cannot claim never started")
            s.reaped.add(role)
            if len(s.reaped)==2:
                s.phase=Phase.REAPED
                s.descriptors.clear()

    def status(self, attempt):
        with self._lock:
            s=self._get(attempt)
            return s.phase,s.reason
