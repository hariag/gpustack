"""Non-admitting witness: read the real staged child before testing its ABI."""
from hashlib import sha256
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import sys

import worker_role_abi as gate


def file_facts(path):
    if path.resolve()!=path or not path.is_file() or path.stat().st_size>4*1024*1024:
        raise RuntimeError("not a bounded installed package file")
    return sha256(path.read_bytes()).hexdigest()


def collect(config):
    gate.verify_no_device()
    if config!=gate._DTK_STAGED_IMAGE or os.geteuid()!=1000:
        raise RuntimeError("not the scoped candidate and execution identity")
    if os.environ.get("PYTHONPATH")!=str(gate._DTK_PLUGIN_MOUNT):
        raise RuntimeError("not the staged-only effective Python path")
    role=Path("/opt/deeplink/role.py")
    with open("/audit/staged-plugin-pins.json","rb") as f:
        pins=json.load(f)
    actual_bundle=gate.verify_files(str(gate._DTK_PLUGIN_MOUNT),pins,str(role),gate._DTK_ROLE_SHA)
    d=importlib.metadata.distribution("vllm")
    dirs=[entry for entry in d.files or () if entry.name=="METADATA"
          and entry.parent.name.endswith(".dist-info")]
    if len(dirs)!=1:
        raise RuntimeError("not one installed distribution METADATA record")
    metadata=Path(d.locate_file(dirs[0]))
    spec=importlib.util.find_spec("vllm")
    if metadata.parent.parent!=gate._DTK_SITE or spec is None or not spec.origin or (
        Path(spec.origin)!=gate._DTK_SITE/"vllm/__init__.py"
    ):
        raise RuntimeError("unexpected installed distribution or active module location")
    files={name:file_facts(gate._DTK_SITE/name) for name in gate._DTK_FILES}
    observed={
        "candidate_config":config,"scope":"same-child readback only, not ABI acceptance",
        "euid":os.geteuid(),"python":sys.executable,"gpu_or_rdma_nodes":False,
        "role_program_sha256":file_facts(role),
        "distribution":d.version,"metadata_record":str(dirs[0]),"metadata_sha256":file_facts(metadata),
        "module":spec.origin,"source_sha256":files,
        "plugin_sha256":{name:file_facts(actual_bundle/name) for name in sorted(pins)},
    }
    print(json.dumps(observed,sort_keys=True),flush=True)
    if (d.version!=gate._DTK_DIST or str(dirs[0])!=gate._DTK_META_REL
         or observed["metadata_sha256"]!=gate._DTK_META_SHA or files!=gate._DTK_FILES):
        raise RuntimeError("observed child differs from the reviewed version/source witness")


if __name__=="__main__":
    if len(sys.argv)!=2:
        raise SystemExit("exact inspected child ID required")
    collect(sys.argv[1])
