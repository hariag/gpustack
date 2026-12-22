"""Create/readback/remove only. Never call start; no Scheduler placement claim."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from uuid import uuid4

from gpustack.native_prefill.protected_profile import ProtectedProfile

PINNED_IMAGE = "sha256:26a0b9eeec3868f7084e94a4075483340046a311f246868405bbe4882876bdff"


def command(*args):
    return subprocess.check_output(args, text=True, timeout=12).strip()


def main(index):
    row = command(
        "nvidia-smi", "-i", str(index), "--query-gpu=uuid,memory.used",
        "--format=csv,noheader,nounits",
    )
    uuid, memory = (x.strip() for x in row.split(","))
    if not re.fullmatch(r"GPU-[0-9a-fA-F-]{36}", uuid) or int(memory) > 32:
        raise ValueError("the approved physical accelerator is not idle")
    if command("nvidia-smi", "-i", str(index), "--query-compute-apps=pid",
               "--format=csv,noheader,nounits"):
        raise ValueError("the physical accelerator has an active compute process")
    docker = lambda *args: command("sudo", "-n", "docker", *args)
    if docker("image", "inspect", PINNED_IMAGE, "--format", "{{.Id}}") != PINNED_IMAGE:
        raise ValueError("the approved cached image is not present")
    marker = uuid4().hex
    label = "gpustack.ai/isolated-gpu-prestart"
    cid = docker(
        "create", "--pull", "never", "--name", f"gpustack-prestart-{marker}",
        "--label", f"{label}={marker}", "--runtime", "runc", "--network", "none",
        "--ipc", "private", "--cgroupns", "private", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--user", "65534:65534",
        "--gpus", f"driver=nvidia,device={uuid}", "--env",
        "NVIDIA_DRIVER_CAPABILITIES=compute,utility", "--entrypoint", "/bin/true",
        PINNED_IMAGE,
    )
    if not re.fullmatch(r"[0-9a-f]{64}", cid):
        raise ValueError("unknown daemon create identity")
    try:
        attrs, = json.loads(docker("inspect", cid))
        ProtectedProfile(PINNED_IMAGE, 65534, 65534, (), uuid).verify_created(
            attrs, container_id=cid,
        )
        assert attrs["State"]["Pid"] == 0
        assert attrs["Config"]["Labels"][label] == marker
        assert attrs["Name"] == f"/gpustack-prestart-{marker}"
        print("real Docker: one physical NVIDIA UUID; no broad device mapping; never started")
    finally:
        docker("rm", "-v", cid)
    assert not docker("ps", "-aq", "--filter", f"id={cid}")
    assert not docker("ps", "-aq", "--filter", f"label={label}={marker}")
    assert not command("nvidia-smi", "-i", str(index), "--query-compute-apps=pid",
                       "--format=csv,noheader,nounits")
    print("exact container removed; no GPU compute process")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--approved-index", type=int, required=True)
    args = p.parse_args()
    main(args.approved_index)
