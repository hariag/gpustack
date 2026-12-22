"""Standalone experimental DLSlime TCP host-staging sidecar. File handoff v1."""
import ctypes
from hashlib import sha256
import ipaddress
import json
import os
from pathlib import Path
import re
import sys
import time

from dlslime import TcpEndpoint

if not __debug__:
    raise SystemExit("This diagnostic must not run with Python optimization")

def read(work, name, deadline=15):
    end=time.monotonic()+deadline
    while time.monotonic()<end:
        try:
            return json.loads((work/name).read_text())
        except FileNotFoundError:
            time.sleep(.01)
    raise TimeoutError(name)

def publish(work, name, value):
    p=work/(name+".tmp")
    with p.open("x") as f:
        json.dump(value,f)
    p.replace(work/name)

def descriptor(info, ip):
    assert type(info) is dict and info["host"] == ip
    assert type(info["port"]) is int and 1 <= info["port"] <= 65535
    assert info.get("mr_info") in ({},None), "unexpected memory region on two-sided connection"
    return info

def identity(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def main():
    role,local_ip,peer_ip,work,stage,*flags=sys.argv[1:]
    assert flags in ([],["--smoke-short"])
    accepted_counts=(4096,8192) if flags else (5505024,7340032)
    assert role in ("source","sink")
    ipaddress.IPv4Address(local_ip)
    ipaddress.IPv4Address(peer_ip)
    assert local_ip!="0.0.0.0" and peer_ip!="0.0.0.0"
    work,stage=Path(work),Path(stage)
    ep=TcpEndpoint(ip=local_ip,port=0)
    local=descriptor(ep.endpoint_info(),local_ip)
    publish(work,"descriptor.json",local)
    peer=descriptor(read(work,"peer.json"),peer_ip)
    assert (local["host"],local["port"])!=(peer["host"],peer["port"])
    ep.connect(peer)
    pair=identity({"transport":"tcp", "source":local if role=="source" else peer,
                   "sink":peer if role=="source" else local})
    publish(work,"ready.json",{"role":role,"pair":pair,"transport":"tcp"})
    cmd=read(work,"go.json")
    assert cmd["pair"]==pair and cmd["transport"]=="tcp"
    attempt=cmd["attempt"]
    assert re.fullmatch("[0-9a-f]{32}",attempt)
    count=cmd["nbytes"]
    assert type(count) is int and count in accepted_counts
    digest=cmd["payload_sha256"]
    assert re.fullmatch("[0-9a-f]{64}",digest)
    bound=dict(attempt=attempt,pair=pair,nbytes=count,payload_sha256=digest,transport="tcp")
    out=stage/(attempt+".kv")
    if role=="source":
        assert read(work,"stale-arm.json") != bound
        print("STALE_ARM_REFUSED",flush=True)
        b=out.read_bytes()
        assert len(b)==count and sha256(b).hexdigest()==digest
        sz=ctypes.create_string_buffer(b,count)
        assert read(work,"sink-arm.json")==bound
        print("SINK_ARM_ACCEPTED",attempt,flush=True)
        assert ep.send((ctypes.addressof(sz),0,count)).wait_for(10)==0
    else:
        assert read(work,"permit-recv.json")==bound
        pad=64
        sz=ctypes.create_string_buffer(b"Z"*(count+2*pad),count+2*pad)
        fut=ep.recv((ctypes.addressof(sz)+pad,0,count))
        publish(work,"sink-arm.json",bound)
        assert fut.wait_for(10)==0
        raw=bytes(sz)
        assert raw[:pad]==raw[-pad:]==b"Z"*pad
        b=raw[pad:-pad]
        assert sha256(b).hexdigest()==digest
        p=out.with_suffix(".kv.tmp")
        with p.open("xb") as f:
            f.write(b)
        os.chmod(p,0o640)
        p.replace(out)
    publish(work,"receipt.json",{"role":role,**bound})
    print("DLSLIME_TCP_CPU_HOST_STAGING_VERIFIED",role,count,digest,flush=True)
    os._exit(0)

if __name__=="__main__":
    main()
