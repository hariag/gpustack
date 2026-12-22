"""Submit a lab-only request in the relevant worker's private namespace."""
import argparse,json,urllib.error,urllib.request
from pathlib import Path

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=["prefill","decode","bad-digest","standalone"])
    p.add_argument("--port",type=int,default=39219)
    p.add_argument("--model",default="qwen-kv-layout")
    p.add_argument("--tokens",type=int,choices=[49,65],required=True)
    p.add_argument("--attempt")
    p.add_argument("--decode-control",type=Path)
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    body={"model":a.model,"prompt":[100]*a.tokens,"max_tokens":1 if a.mode=="prefill" else 2,"temperature":0}
    if a.mode=="prefill":
        if not a.attempt: p.error("--attempt is required")
        body["kv_transfer_params"]={"do_remote_decode":True,"dlslime_attempt":a.attempt}
    if a.mode in ("decode","bad-digest"):
        if not a.decode_control: p.error("--decode-control is required")
        params=body["kv_transfer_params"]=json.loads(a.decode_control.read_text())
        if a.mode=="bad-digest":
            params["dlslime_stage_offer"]["payload_sha256"]="0"*64
    req=urllib.request.Request(f"http://127.0.0.1:{a.port}/v1/completions",data=json.dumps(body).encode(),
                               headers={"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=15) as f:
            status,j=f.status,json.load(f)
    except urllib.error.HTTPError as e:
        status,j=e.code,json.load(e)
    if a.mode=="bad-digest":
        if status!=500: raise SystemExit(f"expected fail-closed HTTP 500, got {status}")
    elif status!=200:
        raise SystemExit(f"expected HTTP 200, got {status}: {j}")
    if a.out: a.out.write_text(json.dumps(j))
    print(json.dumps({"mode":a.mode,"http":status,"response":j}))
if __name__=="__main__":
    main()
