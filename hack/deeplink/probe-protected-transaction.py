"""Opt-in Docker CPU integration for a preapproved already-local image."""
import argparse
import json
import subprocess
import tempfile
import uuid

from gpustack.native_prefill.protected_profile import ProtectedProfile
from gpustack.native_prefill.protected_docker import Component, create_verified


def run(*args):
    return subprocess.check_output(["sudo", "-n", "docker", *args], text=True, timeout=20).strip()


class Object:
    def __init__(self, cid, starts, bad):
        self.id, self.starts, self.bad = cid, starts, bad

    def reload(self):
        self.attrs = json.loads(run("inspect", self.id))[0]
        if self.bad:
            self.attrs["HostConfig"]["Privileged"] = True  # adverse readback only

    def start(self):
        run("start", self.id)
        self.starts.append(self.id)

    def remove(self, **kwargs):
        run("rm", "-fv", self.id)


class Docker:
    def __init__(self, starts, bind):
        self.starts, self.bind = starts, bind

    def create(self, image, *, name, bad=False):
        cid = run("create", "--pull", "never", "--name", name, "--runtime", "runc",
                  "--network", "none", "--ipc", "private", "--cgroupns", "private",
                  "--user", "65534:65534", "--read-only", "--cap-drop", "ALL",
                  "--security-opt", "no-new-privileges", "--mount",
                  f"type=bind,source={self.bind},target=/var/lib/gpustack,readonly",
                  "-e", "NVIDIA_VISIBLE_DEVICES=void", "--entrypoint", "/bin/sh", image, "-ec",
                  "for dir in /dev/nvidia* /dev/infiniband /dev/kfd /dev/dri; do "
                  "test ! -e \"$dir\" || exit 1; done")
        return Object(cid, self.starts, bad)


def check_exit(obj):
    if run("wait", obj.id) != "0":
        raise RuntimeError("fixture process failed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("approved_local_image_id")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="dot-protected-model-bind.") as bind:
        policy = ProtectedProfile(
            args.approved_local_image_id, 65534, 65534,
            ((bind, "/var/lib/gpustack", False),),
        )
        for failure in (True, False):
            starts = []
            prefix = "dot-protected-transaction-" + uuid.uuid4().hex
            specs = tuple(
                Component(prefix + "-" + phase, phase, policy,
                          {"bad": failure and phase == "restart"})
                for phase in ("pause", "init", "run", "restart")
            )
            live = ()
            try:
                try:
                    live = create_verified(Docker(starts, bind), specs, after_init=check_exit)
                except ValueError:
                    if not failure or starts:
                        raise
                else:
                    assert not failure and len(starts) == 4
                    for obj in live:
                        check_exit(obj)
            finally:
                for obj in live:
                    obj.remove()
            assert not run("ps", "-aq", "--filter", "name=" + prefix)
            print("late bad readback: none started; exact cleanup" if failure else
                  "four real runc fixture objects exited 0; exact cleanup")


if __name__ == "__main__":
    main()
