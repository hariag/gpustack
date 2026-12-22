"""Reviewed BW150 role program substituted only in a dedicated staged artifact."""
import json
import os
import re
import sys
from pathlib import Path

MODEL_MOUNT="/models/Qwen3-0.6B"
PLUGIN_MOUNT="/gpustack/deeplink/staged-plugin"
STAGE_MOUNT="/gpustack/deeplink/staged-kv"
ROLE_CONFIG="/gpustack/deeplink/staged-role.json"


def engine_argv(role,config):
    fields={"version","role","served_model","api_port","tenant","source_generation","model_fingerprint"}
    if type(config) is not dict or set(config)!=fields or type(config["version"]) is not int or config["version"]!=1 or config["role"]!=role:
        raise ValueError("unrecognized staged model role config")
    if role not in ("prefill","decode"):
        raise ValueError("unexpected staged role")
    expr=r"[A-Za-z0-9_.:/+-]{1,128}"
    if not all(type(config[k]) is str and re.fullmatch(expr,config[k]) for k in
               ("served_model","tenant","source_generation")):
        raise ValueError("invalid reviewed model role identity")
    if not (type(config["api_port"]) is int and 1024<=config["api_port"]<=65535
            and type(config["model_fingerprint"]) is str
            and re.fullmatch("[a-f0-9]{64}",config["model_fingerprint"])):
        raise ValueError("invalid staged role binding")
    producer=role=="prefill"
    transfer={
        "kv_connector":"DLSlimePrefillStage" if producer else "DLSlimeDecodeStage",
        "kv_connector_module_path":"kv_p_stage" if producer else "kv_d_stage",
        "kv_role":"kv_producer" if producer else "kv_consumer",
        "kv_load_failure_policy":"fail",
        "kv_connector_extra_config":{
          "allow_isolated_stage":True,
          "stage_dir":STAGE_MOUNT,
          "model_fingerprint":config["model_fingerprint"],
          "generation":config["source_generation"],
          "tenant":config["tenant"],
        }}
    return [
        sys.executable,"-m","vllm.entrypoints.openai.api_server",
        "--model",MODEL_MOUNT,"--served-model-name="+config["served_model"],"--host","127.0.0.1",
        "--port",str(config["api_port"]),"--dtype","float16","--block-size","16","--max-model-len","256",
        "--max-num-batched-tokens","256","--max-num-seqs","1","--enforce-eager",
        "--disable-hybrid-kv-cache-manager","--no-enable-prefix-caching",
        "--attention-backend","TRITON_ATTN","--kv-transfer-config",json.dumps(transfer,separators=(",",":")),
    ]


def main(role,path):
    if path!=ROLE_CONFIG or not Path(STAGE_MOUNT).is_dir() or not Path(PLUGIN_MOUNT).is_dir():
        raise ValueError("required private staged role mounts unavailable")
    with Path(path).open("rb") as handle:
        config=json.loads(handle.read(4096))
    args=engine_argv(role,config)
    env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1","PYTHONPATH":PLUGIN_MOUNT,
         "VLLM_USE_V2_MODEL_RUNNER":"0","VLLM_USE_FLASHINFER_SAMPLER":"0"}
    os.execve(sys.executable,args,env)


if __name__=="__main__":
    main(*sys.argv[1:])
