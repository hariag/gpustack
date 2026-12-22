"""No-device vLLM 0.33 connector ABI gate; never initializes an engine or RDMA endpoint."""
import argparse
from hashlib import sha256
import importlib.metadata
import inspect
import json
from pathlib import Path
import re
import sys

FILES=frozenset(("kv_p_stage.py","kv_d_stage.py","kv_tensor.py","kv_wire.py"))
ROLES=(
    ("kv_p_stage","DLSlimePrefillStage","kv_producer"),
    ("kv_d_stage","DLSlimeDecodeStage","kv_consumer"),
)


def insist(condition,message):
    if not condition:
        raise RuntimeError(message)


def verify_files(root,pins,role_program,role_sha):
    root=Path(root)
    role_program=Path(role_program)
    insist(root.is_dir() and root.resolve()==root and set(pins)==FILES and
           {x.name for x in root.iterdir()}==FILES,"unexpected reviewed connector bundle")
    for f,expected in [(root/name,pins[name]) for name in sorted(FILES)]+[(role_program,role_sha)]:
        insist(type(expected) is str and re.fullmatch(r"sha256:[a-f0-9]{64}",expected)
                and f.is_file() and f.resolve()==f and f.stat().st_size<128*1024,
                "not a bounded reviewed file")
        insist("sha256:"+sha256(f.read_bytes()).hexdigest()==expected,"reviewed role/plugin bytes differ")
    return root


def verify_no_device(root=Path("/dev")):
    dev=Path(root)
    names=[dev/"kfd",dev/"mkfd",*dev.glob("nvidia*"),
           *dev.glob("dri/renderD*"),*dev.glob("infiniband/uverbs*")]
    insist(not any(d.exists() or d.is_symlink() for d in names),"ABI probe must not have GPU or RDMA devices")


def connector_probe(root, *, expected_hip_prefix):
    verify_no_device()
    version=importlib.metadata.version("vllm")
    insist(version=="0.33.0","vLLM version does not match reviewed 0.33.0")
    sys.path.insert(0,str(root))
    try:
        import torch
        from vllm.config.kv_transfer import KVTransferConfig
        from vllm.distributed.kv_transfer.kv_connector.factory import KVConnectorFactory
        from vllm.distributed.kv_transfer.kv_connector.v1.base import KVConnectorBase_V1

        hip=torch.version.hip
        insist(type(hip) is str and (hip==expected_hip_prefix or hip.startswith(expected_hip_prefix+".")),
                "runtime does not have the reviewed vendor HIP ABI")
        insist(not torch.cuda.is_initialized(),"GPU runtime initialized before connector import")
        selected=[]
        for module,name,role in ROLES:
            config=KVTransferConfig(
                kv_connector=name,kv_connector_module_path=module,kv_role=role,kv_load_failure_policy="fail",
            )
            cls=KVConnectorFactory.get_connector_class(config)
            insist(issubclass(cls,KVConnectorBase_V1) and
                    "kv_cache_config" in inspect.signature(cls).parameters,
                    "factory did not resolve the expected vLLM V1 connector API")
            insist(Path(inspect.getfile(cls)).resolve()==Path(root)/(module+".py"),
                    "connector was loaded from outside the reviewed mount")
            selected.append(name)
        insist(not torch.cuda.is_initialized(),"connector import initialized GPU runtime")
        return {"vllm":version,"hip":hip,"connectors":selected,"scope":"real import ABI only; no model or GPU execution"}
    finally:
        sys.path.remove(str(root))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--plugin-dir",required=True)
    p.add_argument("--plugin-pins",required=True)
    p.add_argument("--role-program",default="/opt/deeplink/role.py")
    p.add_argument("--role-program-sha256",required=True)
    p.add_argument("--expected-hip-prefix",default="7.2")
    args=p.parse_args()
    try:
        verify_no_device()
        with open(args.plugin_pins,"rb") as f:
            pins=json.load(f)
        root=verify_files(args.plugin_dir,pins,args.role_program,args.role_program_sha256)
        result=connector_probe(root,expected_hip_prefix=args.expected_hip_prefix)
    except (ImportError,OSError,RuntimeError,ValueError,TypeError) as e:
        typ=type(e).__name__
        # Do not print loader paths or native dependency values in ABI errors.
        detail=str(e) if typ=="RuntimeError" and str(e) in {
            "ABI probe must not have GPU or RDMA devices","unexpected reviewed connector bundle",
            "not a bounded reviewed file","reviewed role/plugin bytes differ",
            "vLLM version does not match reviewed 0.33.0","runtime does not have the reviewed vendor HIP ABI",
            "GPU runtime initialized before connector import",
            "connector import initialized GPU runtime","connector was loaded from outside the reviewed mount",
            "factory did not resolve the expected vLLM V1 connector API",
        } else typ
        p.exit(2,"staged role ABI blocked: "+detail+"\n")
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    main()
