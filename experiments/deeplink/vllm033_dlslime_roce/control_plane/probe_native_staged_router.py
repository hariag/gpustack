"""Observer for an already running strictly private staged BW150 Router."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.request import ProxyHandler,build_opener,Request

names=("external_kv_transfer","local_compute","local_cache_hit")
rx=re.compile(r'^vllm:prompt_tokens_by_source_total\{[^}]*source="([^"]+)"[^}]*\}\s+(\S+)')
http=build_opener(ProxyHandler({}))

def call(port,path,body=None,key=None):
    if not 1<=port<=65535:
        raise ValueError("unexpected loopback port")
    headers={"Content-Type":"application/json"} if body is not None else {}
    if key is not None:
        headers["Authorization"]="Bearer "+key
    item=Request(f"http://127.0.0.1:{port}"+path,
                 data=json.dumps(body,separators=(",",":")).encode() if body is not None else None,
                 headers=headers)
    try:
        with http.open(item,timeout=20) as response:
            return response.status,response.read(1<<20)
    except HTTPError as exc:
        return exc.code,exc.read(1<<20)

def metrics(port):
    code,raw=call(port,"/metrics")
    if code!=200:
        raise ValueError("Decode metrics are not ready")
    output={n:0 for n in names}
    for line in raw.decode().splitlines():
        got=rx.match(line)
        if got and got[1] in output:
            output[got[1]]+=float(got[2])
    if not any(output.values()):
        # Counters must actually exist before the observer calculates deltas.
        if not any(rx.match(line) for line in raw.decode().splitlines()):
            raise ValueError("missing role source metrics")
    return output

def observe(model,router,decode,key):
    prompt={"model":model,"prompt":[100]*49,"temperature":0,"max_tokens":2,"stream":False}
    status,raw=call(router,"/v1/models",key=key)
    assert status==200 and model in {item["id"] for item in json.loads(raw)["data"]}
    code,raw=call(decode,"/v1/completions",prompt)
    assert code==200
    baseline=json.loads(raw)
    assert (baseline["usage"]["prompt_tokens"],baseline["usage"]["completion_tokens"])==(49,2)
    before=metrics(decode)
    code,raw=call(router,"/v1/completions",prompt,key)
    assert code==200
    actual=json.loads(raw)
    assert (actual["usage"]["prompt_tokens"],actual["usage"]["completion_tokens"])==(49,2)
    result=actual["choices"][0]["text"]
    assert result==baseline["choices"][0]["text"],"routed output differs from standalone Decode"
    after=metrics(decode)
    delta={n:after[n]-before[n] for n in names}
    assert delta==dict(external_kv_transfer=48,local_compute=1,local_cache_hit=0),delta
    print(json.dumps({"routed_status":200,"decode_delta":delta,"baseline_equal":True,
                      "completion_sha256":hashlib.sha256(result.encode()).hexdigest()},sort_keys=True))
    bad={"model":model,"prompt":[100]*50,"temperature":0,"max_tokens":2,"stream":False}
    code,_=call(router,"/v1/completions",bad,key)
    assert code in (400,502) and metrics(decode)==after
    print(json.dumps({"out_of_profile_status":code,"unchanged_decode_counters":True},sort_keys=True))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--private-plan",type=Path,required=True)
    p.add_argument("--decode-port",type=int,required=True)
    p.add_argument("--served-model",required=True)
    args=p.parse_args()
    # Used only as the private observer in the existing isolated namespace.
    from native_staged_worker_bootstrap import private_json,_scope_guard
    _scope_guard()
    plan=private_json(args.private_plan)
    observe(args.served_model,plan["request"]["port"],args.decode_port,plan["request"]["api_key"])

if __name__=="__main__":
    main()
