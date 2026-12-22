"""Reviewed one-shot DLSlime CPU-staged loopback TCP process; private managed argv only."""
from ctypes import addressof, create_string_buffer
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
from time import monotonic, monotonic_ns, sleep

from dlslime import TcpEndpoint


def need(ok, message):
    if not ok:
        raise RuntimeError(message)


def fingerprint(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def open_regular(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        need(stat.S_ISREG(os.fstat(fd).st_mode),"regular file required")
        return os.fdopen(fd,"rb")
    except BaseException:
        os.close(fd)
        raise


def run(role, device, root, stage):
    need(role in ("source","sink"), "incorrect role")
    need(device=="loopback-tcp", "this adapter accepts only explicit loopback TCP")
    root,stage=Path(root),Path(stage)
    deadline=monotonic()+30

    def read(name):
        path=root/name
        while monotonic()<deadline:
            try:
                with open_regular(path) as f:
                    raw=f.read(16385)
                need(len(raw)<=16384,"invalid control size")
                obj=json.loads(raw)
                need(type(obj) is dict,"invalid control record")
                return obj
            except FileNotFoundError:
                sleep(.02)
        raise TimeoutError("sidecar control unavailable")

    def write(name,obj):
        temp=root/(name+".tmp")
        with temp.open("x",encoding="utf-8") as f:
            json.dump(obj,f)
        temp.replace(root/name)

    def valid(info):
        return (set(info)=={"host","port","mr_info"} and info["host"]=="127.0.0.1"
                and type(info["port"]) is int and 1<=info["port"]<=65535
                and info["mr_info"]=={})

    endpoint=TcpEndpoint(ip="127.0.0.1",port=0)
    local=endpoint.endpoint_info()
    need(valid(local),"unexpected local loopback descriptor")
    write("qp.json",local)
    peer=read("peer.json")
    need(valid(peer) and local["port"]!=peer["port"],"unexpected peer loopback descriptor")
    endpoint.connect(peer)
    source,sink=(local,peer) if role=="source" else (peer,local)
    pair=fingerprint({"transport":"loopback-tcp","source":source,"sink":sink})
    write("ready.json",{"role":role,"pair":pair})
    bound=read("go.json")
    need(set(bound)=={"attempt","pair","nbytes","payload_sha256"} and bound["pair"]==pair
         and type(bound["attempt"]) is str and re.fullmatch("[a-f0-9]{32}",bound["attempt"])
         and type(bound["payload_sha256"]) is str and re.fullmatch("[a-f0-9]{64}",bound["payload_sha256"])
         and type(bound["nbytes"]) is int and bound["nbytes"] in (5_505_024,7_340_032),
         "request does not match reviewed payload and pair")
    count=bound["nbytes"]
    path=stage/(bound["attempt"]+".kv")
    if role=="source":
        with open_regular(path) as f:
            blob=f.read(count+1)
        need(len(blob)==count and sha256(blob).hexdigest()==bound["payload_sha256"],"source digest mismatch")
        buffer=create_string_buffer(blob,count)
        need(read("sink-arm.json")==bound,"unexpected sink arm")
        start=monotonic_ns()
        need(endpoint.send((addressof(buffer),0,count)).wait_for(10)==0,"send completion failed")
        elapsed=monotonic_ns()-start
    else:
        need(read("permit-recv.json")==bound,"unexpected receive permit")
        pad=64
        buffer=create_string_buffer(b"Z"*(count+2*pad),count+2*pad)
        receive=endpoint.recv((addressof(buffer)+pad,0,count))
        start=monotonic_ns()
        write("sink-arm.json",bound)
        need(receive.wait_for(10)==0,"receive completion failed")
        elapsed=monotonic_ns()-start
        raw=bytes(buffer)
        need(raw[:pad]==raw[-pad:]==b"Z"*pad,"receive guard mismatch")
        blob=raw[pad:-pad]
        need(sha256(blob).hexdigest()==bound["payload_sha256"],"sink digest mismatch")
        temp=path.with_suffix(".kv.tmp")
        with temp.open("xb") as f: f.write(blob)
        os.chmod(temp,0o640)
        temp.replace(path)
    write("receipt.json",{"role":role,**bound,"await_completion_ns":elapsed})


if __name__=="__main__":
    run(*sys.argv[1:])
    # Each process owns one endpoint; do not let package-specific Python
    # finalizers block teardown after a verified completion/receipt.
    os._exit(0)

