"""Run two real official DLSlime processes over loopback; no models/devices."""
from hashlib import sha256
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from session_ledger import Bound, Role, Worker
from worker_sidecar_supervisor import ReviewedProgram, RoleRuntime, RoleSupervisor

def wait(fn):
    end=monotonic()+10
    while monotonic()<end:
        result=fn()
        if result is not None:
            return result
        sleep(.02)
    raise TimeoutError("loopback sidecar did not publish")

here=Path(__file__).resolve().parent
script=here/"worker_dlslime_tcp_sidecar.py"
program=ReviewedProgram(Path(sys.executable),script,sha256(script.read_bytes()).hexdigest(),
    "loopback-tcp",tuple((k,os.environ[k]) for k in ("PYTHONPATH","LD_LIBRARY_PATH") if os.environ.get(k)),
    "loopback-tcp")
with TemporaryDirectory(prefix="stage-") as d:
    root=Path(d)
    supervisors=[]
    for index,role in enumerate((Role.SOURCE,Role.SINK),1):
        control=root/f"control{index}"
        stage=root/f"stage{index}"
        control.mkdir(mode=0o700)
        stage.mkdir(mode=0o700)
        runtime=RoleRuntime(Worker(role,"1",str(index),"1/0","m/r/e","a"*64),
                             f"role-{index}","b"*64,f"dev-{index}")
        supervisors.append(RoleSupervisor(control,stage,runtime,program,lambda r=runtime:r,lambda _:True))
    source,sink=supervisors
    for nonce,count in ((1,5505024),(2,7340032)):
        attempt=f"{nonce:032x}"
        blob=bytes(range(256))*(count//256)
        digest=sha256(blob).hexdigest()
        (root/"stage1"/(attempt+".kv")).write_bytes(blob)
        try:
            source.open(attempt,source_packet=(count,digest))
            sink.open(attempt)
            a=wait(lambda:source.descriptor(attempt))
            b=wait(lambda:sink.descriptor(attempt))
            if nonce==1:
                try: source.connect(attempt,{**b,"host":"192.0.2.1"})
                except ValueError: pass
                else: raise AssertionError("non-loopback descriptor accepted")
            source.connect(attempt,b)
            sink.connect(attempt,a)
            pair=wait(lambda:source.ready(attempt))
            assert pair==wait(lambda:sink.ready(attempt))
            bound=Bound(attempt,pair,digest,count)
            source.submit(bound)
            sink.submit(bound)
            sink.allow_receive(bound)
            source.allow_send(wait(lambda:sink.sink_arm(bound)))
            assert wait(lambda:source.receipt(bound))==wait(lambda:sink.receipt(bound))==bound
            assert (root/"stage2"/(attempt+".kv")).read_bytes()==blob
            print(f"PASS DLSlime loopback host bytes={count} digest={digest} two-receipts",flush=True)
        finally:
            assert source.finish(attempt) and sink.finish(attempt)
    assert all(not list((root/f"{part}{i}").iterdir()) for part in ("control","stage") for i in (1,2))
    assert source.close()==sink.close()==[]
    print("PASS rejected non-loopback descriptor and exact cleanup")
