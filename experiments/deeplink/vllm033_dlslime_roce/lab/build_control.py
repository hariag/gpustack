"""Build control JSON only; no model payload is read or transported here."""
import argparse, json
from pathlib import Path

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source-ready",type=Path,required=True)
    ap.add_argument("--sink-ready",type=Path,required=True)
    ap.add_argument("--prefill-response",type=Path,required=True)
    ap.add_argument("--out",type=Path,required=True)
    a=ap.parse_args()
    source=json.loads(a.source_ready.read_text())
    sink=json.loads(a.sink_ready.read_text())
    response=json.loads(a.prefill_response.read_text())
    offer=response["kv_transfer_params"]["dlslime_stage_offer"]
    if source["role"]!="source" or sink["role"]!="sink" or source["pair"]!=sink["pair"]:
        raise ValueError("unpaired RDMA endpoints")
    payload={k:offer[k] for k in ("attempt","payload_sha256","nbytes")}
    payload["pair"]=source["pair"]
    a.out.mkdir(mode=0o700,exist_ok=False)
    for name,content in (
      ("go.json",payload),
      ("stale-arm.json",{**payload,"pair":"0"*64}),
      ("permit-recv.json",payload),
      ("decode.json",{"do_remote_prefill":True,"dlslime_attempt":offer["attempt"],"dlslime_stage_offer":offer}),
    ):
      (a.out/name).write_text(json.dumps(content))
if __name__=="__main__":
    main()
