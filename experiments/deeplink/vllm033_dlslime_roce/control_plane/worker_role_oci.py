"""Offline evidence gate for the staged role OCI recipe. Never operates Docker."""
from dataclasses import dataclass
from hashlib import sha256
import argparse
import json
from pathlib import Path
import re

DIGEST=re.compile(r"sha256:[a-f0-9]{64}\Z")
VENDOR="org.opencontainers.image.base.digest"
PARENT="org.gpustack.experimental.dlslime.parent.config"
ROLE="org.gpustack.experimental.dlslime.role.program"
PROFILE="org.gpustack.experimental.dlslime.profile"


class Rejected(ValueError):
    pass


def demand(condition,message):
    if not condition:
        raise Rejected(message)


def digest(value):
    return type(value) is str and DIGEST.fullmatch(value) is not None


def hashfile(path):
    path=Path(path)
    demand(path.is_file() and not path.is_symlink() and path.stat().st_size<128*1024,
           "invalid reviewed role program")
    return "sha256:"+sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Pins:
    parent_config: str
    vendor_manifest: str
    role_program: str

    def validate(self):
        demand(all(digest(x) for x in (self.parent_config,self.vendor_manifest,self.role_program)),
               "invalid approved pin format")
        demand(len({self.parent_config,self.vendor_manifest,self.role_program})==3,
               "OCI config, vendor manifest and role program are distinct review keys")


def labels(image):
    config=image.get("Config") or {}
    return config.get("Labels") or {}


def layers(image):
    rootfs=image.get("RootFS") or {}
    result=rootfs.get("Layers") or []
    demand(rootfs.get("Type")=="layers" and type(result) is list and result
           and all(digest(x) for x in result),"invalid rootfs layer evidence")
    return result


def approved_parent(pins,inventory,role_program):
    pins.validate()
    demand(hashfile(role_program)==pins.role_program,"role recipe bytes do not match review")
    demand(type(inventory) is list and all(type(x) is dict for x in inventory),"invalid local image inventory")
    parents=[image for image in inventory if image.get("Id")==pins.parent_config]
    demand(len(parents)==1,"approved parent config not present locally")
    image=parents[0]
    demand(image.get("Os")=="linux" and image.get("Architecture")=="amd64","wrong role platform")
    parent_layers=layers(image)
    repos=image.get("RepoDigests") or []
    registry_reference=any(type(x) is str and x.endswith("@"+pins.vendor_manifest) for x in repos)
    lineage_label=(labels(image).get(VENDOR)==pins.vendor_manifest)
    demand(registry_reference or lineage_label,"local parent lacks recorded vendor manifest lineage")
    return {
        "parent_config":pins.parent_config,"vendor_manifest":pins.vendor_manifest,
        "role_program":pins.role_program,"platform":"linux/amd64",
        "lineage_evidence":"local_repository_digest" if registry_reference else "reviewed_parent_label",
        "parent_layer_count":len(parent_layers),
        "scope":"local-evidence-only; no registry verification; no build performed",
    },image


def verify_overlay(pins,parent,candidate,expected_child_config):
    demand(digest(expected_child_config) and expected_child_config!=pins.parent_config,
           "a separate recorded staged config ID is required")
    demand(candidate.get("Id")==expected_child_config and candidate.get("Os")==parent.get("Os")
           and candidate.get("Architecture")==parent.get("Architecture"),"candidate config or platform mismatch")
    candidate_labels=labels(candidate)
    demand(all(candidate_labels.get(k)==v for k,v in {
        VENDOR:pins.vendor_manifest,PARENT:pins.parent_config,ROLE:pins.role_program,PROFILE:"bw150-lab-v1",
    }.items()),"candidate OCI recipe labels differ from review")
    parent_chain=layers(parent)
    candidate_chain=layers(candidate)
    demand(candidate_chain[:-1]==parent_chain,"not the expected single-layer overlay on the reviewed parent")
    return {"candidate_config":expected_child_config,"overlay_diffid":candidate_chain[-1],
            "scope":"local OCI lineage only; role bytes/ABI require the no-device probe"}


def ordered_inspect(path):
    with open(path,"rb") as f:
        return json.load(f)


def cli():
    p=argparse.ArgumentParser(prog="worker-role-oci-evidence")
    p.add_argument("--parent-config",required=True)
    p.add_argument("--vendor-manifest",required=True)
    p.add_argument("--role-program-sha256",required=True)
    p.add_argument("--role-program",required=True)
    p.add_argument("--local-inventory",required=True)
    p.add_argument("--candidate-inspect")
    p.add_argument("--candidate-config")
    args=p.parse_args()
    try:
        pins=Pins(args.parent_config,args.vendor_manifest,args.role_program_sha256)
        evidence,parent=approved_parent(pins,ordered_inspect(args.local_inventory),args.role_program)
        if args.candidate_inspect or args.candidate_config:
            demand(bool(args.candidate_inspect and args.candidate_config),"both candidate inputs required")
            candidate=ordered_inspect(args.candidate_inspect)
            demand(type(candidate) is list and len(candidate)==1,"inspect exactly one candidate")
            evidence["candidate"]=verify_overlay(pins,parent,candidate[0],args.candidate_config)
    except (OSError,ValueError,TypeError) as exc:
        p.exit(2,"staged OCI blocked: "+str(exc)+"\n")
    print(json.dumps(evidence,sort_keys=True))


if __name__=="__main__":
    cli()
