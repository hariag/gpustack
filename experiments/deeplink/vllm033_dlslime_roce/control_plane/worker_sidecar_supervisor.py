"""Private Worker adapter for reviewed one-shot sidecars. No HTTP/SSH entry."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
from threading import RLock
from time import monotonic
from typing import Callable

from session_ledger import Bound, Role, Worker, canonical, require

_HEX = re.compile(r"[a-f0-9]{64}\Z")
_ATTEMPT = re.compile(r"[a-f0-9]{32}\Z")
_SIZE = (5_505_024, 7_340_032)
_FILES = (".kv", ".kv.tmp", ".json", ".json.tmp")
_CONTROL_LIMIT = 16 * 1024


def read_private_json(path):
    try:
        handle = open_regular(path)
    except FileNotFoundError:
        return None
    with handle:
        require(0 < os.fstat(handle.fileno()).st_size <= _CONTROL_LIMIT,
                "malformed sidecar control record")
        raw = handle.read(_CONTROL_LIMIT + 1)
    require(len(raw) <= _CONTROL_LIMIT, "oversized sidecar control record")
    value = json.loads(raw)
    require(type(value) is dict, "invalid sidecar control object")
    return value


def atomic_record(root, name, body):
    raw = json.dumps(body, separators=(",", ":")).encode()
    require(len(raw) <= _CONTROL_LIMIT, "oversized control record")
    path = root / name
    require(not path.exists(), "control record already published")
    tmp = root / (name+".new")
    with tmp.open("xb") as handle:
        handle.write(raw)
    tmp.replace(path)


def fixed_stage(root):
    path = Path(root)
    require(path.is_absolute() and path.resolve() == path and path.is_dir(),
            "runtime stage must be an existing canonical directory")
    s = path.stat()
    require(s.st_uid == os.getuid() and not (s.st_mode & 0o027), "unsafe runtime stage")
    return path


@dataclass(frozen=True)
class RoleRuntime:
    """Worker-authenticated persisted assignment plus actually running workload readback."""
    assignment: Worker
    workload_id: str
    model_tree_sha256: str
    accelerator_id: str


@dataclass(frozen=True)
class ReviewedProgram:
    python: Path
    script: Path
    script_sha256: str
    device: str
    env: tuple[tuple[str,str], ...] = ()
    transport: str = "roce"

    def validate(self):
        # Absolute interpreter and native library environment are from reviewed
        # image/config, never from an inference request or peer descriptor.
        require(self.python.is_absolute() and self.python.is_file(), "unknown interpreter")
        require(self.script.is_absolute() and self.script.resolve() == self.script
                and self.script.is_file(), "unknown sidecar")
        with self.script.open("rb") as f:
            require(sha256(f.read(128 * 1024 + 1)).hexdigest() == self.script_sha256
                    and self.script.stat().st_size <= 128 * 1024, "sidecar pin mismatch")
        require(type(self.device) is str and re.fullmatch(r"[A-Za-z0-9_:-]{1,64}",self.device),
                "invalid reviewed device")
        require(self.transport in ("roce","loopback-tcp")
                and (self.transport=="loopback-tcp")==(self.device=="loopback-tcp"),
                "wrong reviewed sidecar transport")
        keys = [k for k,_ in self.env]
        require(len(set(keys)) == len(keys) and all(k in {
            "PYTHONPATH","LD_LIBRARY_PATH","IBV_DRIVERS","SLIME_GID_INDEX",
            "SLIME_META_INLINE_BYTES",
        } for k in keys), "unapproved sidecar runtime environment")


@dataclass
class _Job:
    stamp: RoleRuntime
    attempt: str
    root: Path
    stage: Path
    process: subprocess.Popen
    deadline: float
    peer: dict | None = None
    pair: str | None = None
    bound: Bound | None = None
    armed: bool = False
    delivered: bool = False
    stopped: bool = False
    source_packet: tuple[int,str] | None = None


def open_regular(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        require(stat.S_ISREG(os.fstat(fd).st_mode),"regular file required")
        return os.fdopen(fd,"rb")
    except BaseException:
        os.close(fd)
        raise


def verify_packet(packet, size, expected):
    with open_regular(packet) as f:
        require(os.fstat(f.fileno()).st_size==size,"wrong staged packet")
        digest=sha256(f.read(size+1)).hexdigest()
    require(digest==expected, "staged digest mismatch")


def _wire(bound):
    return {"attempt":bound.attempt, "pair":bound.pair_sha256,
            "payload_sha256":bound.payload_sha256, "nbytes":bound.nbytes}


class RoleSupervisor:
    """Server owns request authority. Worker supplies current workload and quiescence.

    Call from one trusted Worker lifetime. Invoke sweep on a bounded cadence
    and close on managed workload stop. Do not bind to public routing or accept
    commands/paths/env from request bodies. This does not persist leases across
    Worker restart; a runtime cgroup/service must own child cleanup on crash.
    """
    def __init__(self, root, stage, stamp, program,
                 current: Callable[[], RoleRuntime | None],
                 engine_quiescent: Callable[[str], bool], clock=monotonic, capacity=1):
        stamp.assignment.validate()
        require(type(stamp.workload_id) is str and bool(stamp.workload_id)
                and type(stamp.accelerator_id) is str and bool(stamp.accelerator_id)
                and type(stamp.model_tree_sha256) is str and _HEX.fullmatch(stamp.model_tree_sha256),
                "invalid runtime identity")
        require(type(capacity) is int and 0 < capacity <= 4, "invalid capacity")
        self._stage = fixed_stage(stage)
        self._root = fixed_stage(root)
        require(self._root != self._stage and (self._root.stat().st_mode & 0o077) == 0,
                "sidecar control directory must be private and separate")
        self._stamp,self._program,self._current = stamp,program,current
        self._quiescent,self._clock,self._capacity = engine_quiescent,clock,capacity
        self._jobs,self._seen,self._lock = {},set(),RLock()
        self._closed = False

    @property
    def runtime(self):
        return self._stamp

    def open(self, attempt, ttl=20, *, source_packet=None):
        require(type(attempt) is str and _ATTEMPT.fullmatch(attempt), "invalid attempt")
        require(type(ttl) in (int,float) and 0 < ttl <= 30, "invalid sidecar deadline")
        with self._lock:
            require(not self._closed and self._current() == self._stamp, "workload no longer assigned")
            require(attempt not in self._seen and len(self._seen) < 4096 and
                    len(self._jobs) < self._capacity, "sidecar attempt capacity or replay")
            if source_packet is None:
                require(not any((self._stage/(attempt+s)).exists() for s in _FILES),
                        "attempt stage already exists")
            else:
                # StageCoordinator can adopt only the exact already-completed
                # producer packet of the current, authenticated request.
                require(self._stamp.assignment.role is Role.SOURCE and type(source_packet) is tuple
                        and len(source_packet)==2 and source_packet[0] in _SIZE
                        and type(source_packet[1]) is str and _HEX.fullmatch(source_packet[1]),
                        "invalid source packet")
                require(not any((self._stage/(attempt+s)).exists() for s in (".kv.tmp",".json.tmp")),
                        "source stage still being published")
                verify_packet(self._stage/(attempt+".kv"),*source_packet)
            self._program.validate()
            root=self._root/attempt
            root.mkdir(mode=0o700)
            try:
                child=subprocess.Popen(
                    [str(self._program.python),"-B",str(self._program.script),
                     self._stamp.assignment.role.value,self._program.device,str(root),str(self._stage)],
                    cwd=root,env={"PATH":"/usr/bin:/bin",**dict(self._program.env)},
                    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                    start_new_session=True,umask=0o077,
                )
            except BaseException:
                root.rmdir()
                raise
            self._seen.add(attempt)
            self._jobs[attempt]=_Job(self._stamp,attempt,root,self._stage,child,self._clock()+ttl,source_packet=source_packet)

    def _job(self, attempt):
        require(attempt in self._jobs, "unknown Worker sidecar attempt")
        job=self._jobs[attempt]
        if self._clock() >= job.deadline or self._current() != job.stamp:
            self._terminate(job)
        require(not job.stopped, "sidecar expired or workload changed")
        require(job.process.poll() in (None,0), "sidecar failed")
        return job

    def descriptor(self, attempt):
        with self._lock:
            job=self._job(attempt)
            return read_private_json(job.root/"qp.json")

    def connect(self, attempt, peer):
        require(type(peer) is dict and peer, "invalid peer descriptor")
        with self._lock:
            job=self._job(attempt)
            local=read_private_json(job.root/"qp.json")
            require(local is not None and job.peer is None and job.process.poll() is None,
                    "local endpoint not prepared")
            source,sink=(local,peer) if job.stamp.assignment.role is Role.SOURCE else (peer,local)
            require(source != sink, "peer descriptor is same as local")
            payload={"source":source,"sink":sink}
            if self._program.transport=="loopback-tcp":
                for desc in (source,sink):
                    require(set(desc)=={"host","port","mr_info"} and desc["host"]=="127.0.0.1"
                            and type(desc["port"]) is int and 1<=desc["port"]<=65535
                            and desc["mr_info"]=={}, "invalid loopback TCP descriptor")
                payload["transport"]="loopback-tcp"
            atomic_record(job.root,"peer.json",peer)
            job.peer=peer
            job.pair=canonical(payload)

    def ready(self, attempt):
        with self._lock:
            job=self._job(attempt)
            outcome=read_private_json(job.root/"ready.json")
            if outcome is None:
                return None
            require(job.pair and outcome == {"pair":job.pair,"role":job.stamp.assignment.role.value},
                    "sidecar reported a different connected pair")
            return job.pair

    def submit(self, bound):
        require(isinstance(bound,Bound) and type(bound.nbytes) is int and bound.nbytes in _SIZE
                and type(bound.payload_sha256) is str and _HEX.fullmatch(bound.payload_sha256),
                "unsupported payload")
        with self._lock:
            job=self._job(bound.attempt)
            require(job.bound is None and self.ready(bound.attempt)==bound.pair_sha256
                    and job.process.poll() is None, "current pair not ready")
            require(job.source_packet is None or job.source_packet == (bound.nbytes,bound.payload_sha256),
                    "source packet not bound to this request")
            atomic_record(job.root,"go.json",_wire(bound))
            job.bound=bound

    def allow_receive(self, bound):
        with self._lock:
            job=self._job(bound.attempt)
            require(job.stamp.assignment.role is Role.SINK and job.bound == bound
                    and not job.armed and job.process.poll() is None, "sink cannot arm")
            atomic_record(job.root,"permit-recv.json",_wire(bound))
            job.armed=True

    def sink_arm(self, bound):
        with self._lock:
            job=self._job(bound.attempt)
            require(job.stamp.assignment.role is Role.SINK and job.bound == bound and job.armed,
                    "no authorized receive")
            receipt=read_private_json(job.root/"sink-arm.json")
            if receipt is None:
                return None
            require(receipt==_wire(bound), "stale receive arm")
            return bound

    def allow_send(self, verified_sink_arm):
        with self._lock:
            job=self._job(verified_sink_arm.attempt)
            require(job.stamp.assignment.role is Role.SOURCE and job.bound == verified_sink_arm
                    and not job.armed and job.process.poll() is None, "source cannot send")
            atomic_record(job.root,"sink-arm.json",_wire(verified_sink_arm))
            job.armed=True

    def receipt(self, bound):
        """Return only after real subprocess exit zero and rereading the actual stage bytes."""
        with self._lock:
            job=self._job(bound.attempt)
            require(job.armed and job.bound==bound and not job.delivered, "no pending verified transfer")
            if job.process.poll() is None:
                return None
            receipt=read_private_json(job.root/"receipt.json")
            require(receipt is not None, "sidecar did not publish a receipt")
            elapsed=receipt.pop("await_completion_ns",None)
            require(type(elapsed) is int and elapsed >= 0 and receipt == {
                **_wire(bound),"role":job.stamp.assignment.role.value}, "sidecar receipt mismatch")
            packet=job.stage/(job.attempt+".kv")
            verify_packet(packet,bound.nbytes,bound.payload_sha256)
            require(self._current()==job.stamp and self._clock()<job.deadline,"assignment or lease expired")
            job.delivered=True
            return bound

    @staticmethod
    def _terminate(job):
        if job.stopped:
            return
        child=job.process
        if child.poll() is None:
            try: os.killpg(child.pid,signal.SIGTERM)
            except ProcessLookupError: pass
            try: child.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                try: os.killpg(child.pid,signal.SIGKILL)
                except ProcessLookupError: pass
                child.wait(timeout=1)
        job.stopped=True

    def finish(self, attempt):
        """False means engine may still reference stage; caller must retry after stop/drain."""
        with self._lock:
            job=self._jobs.get(attempt)
            if job is None:
                return True
            self._terminate(job)
            if not self._quiescent(attempt):
                return False
            for suffix in _FILES:
                (job.stage/(attempt+suffix)).unlink(missing_ok=True)
            shutil.rmtree(job.root)
            del self._jobs[attempt]
            return True

    def sweep(self):
        with self._lock:
            doomed=[k for k,j in self._jobs.items() if j.stopped or j.process.poll() not in (None,0)
                    or self._clock() >= j.deadline or self._current()!=j.stamp]
            return [k for k in doomed if not self.finish(k)]

    def close(self):
        with self._lock:
            self._closed=True
            return [k for k in list(self._jobs) if not self.finish(k)]
