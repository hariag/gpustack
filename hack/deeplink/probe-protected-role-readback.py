"""Validate a never-started, operator-owned Docker CPU fixture inspect JSON."""
import argparse
import copy
import json
import sys

from gpustack.native_prefill.protected_profile import ProtectedProfile

parser = argparse.ArgumentParser()
parser.add_argument("--id", required=True)
parser.add_argument("--image", required=True)
parser.add_argument("--fixture-dir", required=True)
args = parser.parse_args()
(actual,) = json.load(sys.stdin)
profile = ProtectedProfile(
    args.image, 65534, 65534, ((args.fixture_dir, "/var/lib/gpustack", False),),
)
profile.verify_created(actual, container_id=args.id)
for key, value in (
    ("Privileged", True), ("NetworkMode", "host"), ("PidMode", "host"),
    ("Runtime", "nvidia"), ("ReadonlyRootfs", False), ("Devices", [{}]),
    ("DeviceRequests", [{"Count": -1}]),
    ("SecurityOpt", ["seccomp=unconfined"]), ("CapAdd", ["SYS_ADMIN"]),
):
    changed = copy.deepcopy(actual)
    changed["HostConfig"][key] = value
    try:
        profile.verify_created(changed, container_id=args.id)
    except ValueError:
        pass
    else:
        raise RuntimeError(f"unexpectedly accepted changed {key}")
print("real daemon create/readback CPU accepted; nine adverse readbacks rejected; never started")
