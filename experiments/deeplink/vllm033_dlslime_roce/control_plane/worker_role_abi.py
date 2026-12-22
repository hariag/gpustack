"""No-device vLLM 0.33 connector ABI gate; never initializes an engine or RDMA endpoint."""
import argparse
from hashlib import sha256
import importlib.metadata
import importlib.util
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


# This exception is deliberately bound to one local OCI config and one reviewed
# DTK wheel. It is not a version-prefix or a general vendor-wheel policy.
_DTK_STAGED_IMAGE="sha256:0026005daac3c48a58f7563224775c10fefe0e7567eb3b00d85b997b6f154b6d"
_DTK_DIST="0.33.0+dtk2610.torch2130.2612042108.g6d95a5"
_DTK_PYTHON="/usr/local/bin/python3"
_DTK_SITE=Path("/usr/local/lib/python3.12/site-packages")
_DTK_HIP="7.2.26365"
_DTK_PLUGIN_MOUNT=Path("/gpustack/deeplink/staged-plugin")
_DTK_ROLE_SHA="sha256:6c620fd7f0583e115840b59f8cc1438cfe9daeb21d3b75db37c3e44b0d312e6d"
_DTK_META_REL="vllm-0.33.0+dtk2610.torch2130.2612042108.g6d95a5.dist-info/METADATA"
_DTK_META_SHA="c46b3b3d8fa2e0d59f3678c7488cf462dd7f72631adc08bc3c443db0a91883b4"
_DTK_FILES={
    "vllm/__init__.py":"087e15875e49ba50f4969c2229d450bb8397302ea9344b3a3bd06ee400263ebd",
    "vllm/version.py":"2b08ab3f9bd3412cc40ff0d239b18d18d101369c329460cd07d718f658b97fba",
    "vllm/_version.py":"521947066d8fcd4b8b9cdbe2f9beee27fa2937d4ba2fa06fb22e8d9fc51a6001",
    "vllm/distributed/kv_transfer/kv_connector/factory.py":"029202ea640823ac5cf9b0517bcc7d28daafde265ceb40eb4c8dd209093103b6",
    "vllm/distributed/kv_transfer/kv_connector/v1/base.py":"3af87e036c13ac36132471e4253cc10847be323891e3c18ce20b30c03aaac8f7",
    "vllm/entrypoints/openai/api_server.py":"470ff555bdc19f8e17edf4ee7b6ec3f49ff5af0f773e2a7f91bab536e2239109",
    "vllm/config/kv_transfer.py":"6c1aee67cd39507cd52df37725e88ced5baa63037c6912be011c8aa36ca55bfa",
}


def select_vllm_version(version, staged_image):
    if staged_image is None:
        insist(version=="0.33.0","vLLM version does not match reviewed 0.33.0")
        return False
    insist(staged_image==_DTK_STAGED_IMAGE and version==_DTK_DIST,
           "candidate is not the exact reviewed BW150 staged OCI and DTK wheel")
    return True


def verify_reviewed_bytes(path, expected):
    insist(path.resolve()==path and path.is_file() and path.stat().st_size<4*1024*1024
           and sha256(path.read_bytes()).hexdigest()==expected,
           "selected DTK package bytes differ from review")


def verify_dtk_wheel(distribution):
    insist(sys.executable==_DTK_PYTHON,"selected DTK interpreter differs from review")
    metadata=[entry for entry in distribution.files or ()
              if entry.name=="METADATA" and entry.parent.name.endswith(".dist-info")]
    insist(len(metadata)==1 and str(metadata[0])==_DTK_META_REL,
           "selected DTK distribution metadata location differs from review")
    insist(Path(distribution.locate_file(metadata[0]))==_DTK_SITE/_DTK_META_REL
           and Path(distribution.locate_file("vllm/__init__.py"))==_DTK_SITE/"vllm/__init__.py",
           "selected DTK distribution root differs from review")
    spec=importlib.util.find_spec("vllm")
    insist(spec is not None and spec.origin==str(_DTK_SITE/"vllm/__init__.py"),
           "selected DTK module differs from review")
    verify_reviewed_bytes(_DTK_SITE/_DTK_META_REL,_DTK_META_SHA)
    for name,digest in _DTK_FILES.items():
        verify_reviewed_bytes(_DTK_SITE/name,digest)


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


def connector_probe(root, *, expected_hip_prefix, staged_image=None):
    verify_no_device()
    distribution=importlib.metadata.distribution("vllm")
    version=distribution.version
    dtk=select_vllm_version(version,staged_image)
    sys.path.insert(0,str(root))
    try:
        if dtk:
            verify_dtk_wheel(distribution)
        import torch
        import vllm
        from vllm.config.kv_transfer import KVTransferConfig
        from vllm.distributed.kv_transfer.kv_connector.factory import KVConnectorFactory
        from vllm.distributed.kv_transfer.kv_connector.v1.base import KVConnectorBase_V1

        hip=torch.version.hip
        insist(type(hip) is str and (hip==expected_hip_prefix or hip.startswith(expected_hip_prefix+".")),
                "runtime does not have the reviewed vendor HIP ABI")
        if dtk:
            insist(vllm.__version__=="0.33.0" and hip==_DTK_HIP and
                   Path(vllm.__file__)==_DTK_SITE/"vllm/__init__.py" and
                   Path(inspect.getfile(KVConnectorFactory))==_DTK_SITE/"vllm/distributed/kv_transfer/kv_connector/factory.py" and
                   Path(inspect.getfile(KVTransferConfig))==_DTK_SITE/"vllm/config/kv_transfer.py" and
                   Path(inspect.getfile(KVConnectorBase_V1))==_DTK_SITE/"vllm/distributed/kv_transfer/kv_connector/v1/base.py",
                   "loaded DTK engine identity differs from review")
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
        result={"vllm":version,"vllm_distribution":version,"vllm_module":vllm.__version__,"hip":hip,"connectors":selected,
                "scope":"real import ABI only; no model or GPU execution"}
        if dtk:
            result["reviewed_staged_config"]=_DTK_STAGED_IMAGE
        return result
    finally:
        sys.path.remove(str(root))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--plugin-dir",required=True)
    p.add_argument("--plugin-pins",required=True)
    p.add_argument("--role-program",default="/opt/deeplink/role.py")
    p.add_argument("--role-program-sha256",required=True)
    p.add_argument("--expected-hip-prefix",default="7.2")
    p.add_argument("--bw150-staged-image-config",
                   help="Opt in for the one reviewed local BW150 staged config ID from trusted docker inspect")
    args=p.parse_args()
    try:
        verify_no_device()
        with open(args.plugin_pins,"rb") as f:
            pins=json.load(f)
        root=verify_files(args.plugin_dir,pins,args.role_program,args.role_program_sha256)
        if args.bw150_staged_image_config is not None:
            insist(root==_DTK_PLUGIN_MOUNT and args.role_program=="/opt/deeplink/role.py" and
                   args.role_program_sha256==_DTK_ROLE_SHA,
                   "probe does not use the reviewed staged role paths and pin")
        result=connector_probe(root,expected_hip_prefix=args.expected_hip_prefix,
                               staged_image=args.bw150_staged_image_config)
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
            "candidate is not the exact reviewed BW150 staged OCI and DTK wheel",
            "selected DTK interpreter differs from review",
            "selected DTK distribution metadata location differs from review",
            "selected DTK distribution root differs from review",
            "selected DTK module differs from review","selected DTK package bytes differ from review",
            "loaded DTK engine identity differs from review","probe does not use the reviewed staged role paths and pin",
        } else typ
        p.exit(2,"staged role ABI blocked: "+detail+"\n")
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    main()
