"""Construct immutable v1 TCP control from authenticated out-of-band input."""
import argparse
import json
from pathlib import Path
import re

def obj(p):
    d=json.loads(p.read_text())
    if not isinstance(d,dict):
        raise ValueError("expected JSON object")
    return d

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-ready",required=True,type=Path)
    p.add_argument("--sink-ready",required=True,type=Path)
    p.add_argument("--prefill-response",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    a=p.parse_args()
    s,t=map(obj,[a.source_ready,a.sink_ready])
    pair=s["pair"]
    if (s.get("role"),t.get("role"))!=("source","sink") or any(r.get("transport")!="tcp" or r.get("pair")!=pair for r in (s,t)) or not re.fullmatch("[0-9a-f]{64}",pair):
        raise ValueError("TCP endpoints are not the current allocated pair")
    offer=obj(a.prefill_response)["kv_transfer_params"]["dlslime_stage_offer"]
    attempt=offer["attempt"]
    checksum=offer["payload_sha256"]
    nbytes=offer["nbytes"]
    if not re.fullmatch("[0-9a-f]{32}",attempt) or not re.fullmatch("[0-9a-f]{64}",checksum) or type(nbytes) is not int or nbytes not in (5505024,7340032):
        raise ValueError("unexpected trial offer")
    payload=dict(pair=pair,transport="tcp",attempt=attempt,payload_sha256=checksum,nbytes=nbytes)
    if pair=="0"*64:
        raise ValueError("reserved stale-pair marker")
    a.out.mkdir(mode=0o700)
    for name,value in (
        ("go.json",payload),
        ("stale-arm.json",{**payload,"pair":"0"*64}),
        ("permit-recv.json",payload),
        ("decode.json",{"do_remote_prefill":True,"dlslime_attempt":attempt,"dlslime_stage_offer":offer}),
    ):
        with (a.out/name).open("x") as f:
            json.dump(value,f)

if __name__=="__main__":
    main()
