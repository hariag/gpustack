"""Single-shot model KV transfer with attempt/connection-bound receive arm."""
from pathlib import Path
import ctypes
import json
import hashlib
import os
import re
import sys
import time
from dlslime import RDMAEndpoint

if not __debug__:
    raise SystemExit("The isolated RDMA lab probe must not run with Python optimization")

role, dev, work, stage = sys.argv[1:]
assert role in ("source", "sink")
work, stage = Path(work), Path(stage)

def read(name, deadline=105):
    end=time.monotonic()+deadline
    while time.monotonic()<end:
        try:
            return json.loads((work/name).read_text())
        except FileNotFoundError:
            time.sleep(.02)
    raise TimeoutError(name)

def publish(name, value):
    temp=work/(name+".tmp")
    temp.write_text(json.dumps(value))
    temp.replace(work/name)

def identity(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":")).encode()).hexdigest()

ep=RDMAEndpoint(device_name=dev,ib_port=1,link_type="RoCE",num_qp=1)
local=ep.endpoint_info()
publish("qp.json",local)
peer=read("peer.json")
ep.connect(peer)
pair=identity({"source": local if role=="source" else peer, "sink": peer if role=="source" else local})
publish("ready.json", {"role":role,"pair":pair})
cmd=read("go.json")
assert cmd["pair"]==pair
attempt=cmd["attempt"]
assert re.fullmatch("[0-9a-f]{32}",attempt)
count=cmd["nbytes"]
assert type(count) is int and count in (5505024,7340032)
target=stage/(attempt+".kv")
nonce=cmd["payload_sha256"]
assert re.fullmatch("[0-9a-f]{64}",nonce)
bound={"attempt":attempt,"pair":pair,"payload_sha256":nonce,"nbytes":count}
if role=="source":
    assert read("stale-arm.json",10) != bound
    print("STALE_ARM_REFUSED",flush=True)
    blob=target.read_bytes()
    assert len(blob)==count and hashlib.sha256(blob).hexdigest()==nonce
    data=ctypes.create_string_buffer(blob,count)
    assert read("sink-arm.json",10)==bound
    armed=time.monotonic_ns()
    print("SINK_ARM_ACCEPTED",attempt,flush=True)
    assert ep.send((ctypes.addressof(data),0,count)).wait()==0
    xfer_ns=time.monotonic_ns()-armed
else:
    permitted=read("permit-recv.json",10)
    assert permitted==bound
    pad=64
    data=ctypes.create_string_buffer(b'Z'*(count+2*pad),count+2*pad)
    received=ep.recv((ctypes.addressof(data)+pad,0,count))
    armed=time.monotonic_ns()
    publish("sink-arm.json",bound)
    print("SINK_RECV_SUBMITTED",attempt,flush=True)
    assert received.wait()==0
    xfer_ns=time.monotonic_ns()-armed
    entire=bytes(data)
    assert entire[:pad]==entire[-pad:]==b'Z'*pad
    blob=entire[pad:-pad]
    assert hashlib.sha256(blob).hexdigest()==nonce
    tmp=target.with_suffix(".kv.tmp")
    with tmp.open("xb") as f: f.write(blob)
    os.chmod(tmp,0o640)
    tmp.replace(target)
publish("receipt.json",{"role":role,**bound,"await_completion_ns":xfer_ns})
print("DLSLIME_MODEL_KV_ROCE_VERIFIED",role,count,nonce,xfer_ns,flush=True)
os._exit(0)
