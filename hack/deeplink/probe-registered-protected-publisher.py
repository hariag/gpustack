"""Real Docker labels/start/no-device/cleanup; authority client is a fixture."""

import argparse
import json
import subprocess
import tempfile
import uuid
from types import SimpleNamespace as S
from unittest.mock import patch

from gpustack.native_prefill.protected_docker import Component
from gpustack.native_prefill.protected_profile import ProtectedProfile
from gpustack.native_prefill.registered_publisher import (
    RegisteredCandidate,
    RegisteredPublisher,
)


def docker(*args):
    return subprocess.check_output(
        ["sudo", "-n", "docker", *args], text=True, timeout=20,
    ).strip()


class Container:
    def __init__(self, cid, collection):
        self.id, self.collection = cid, collection

    def reload(self):
        self.attrs = json.loads(docker("inspect", self.id))[0]

    def start(self):
        docker("start", self.id)
        self.collection.starts.append(self.id)

    def wait(self, timeout):
        return {"StatusCode": int(docker("wait", self.id))}

    def remove(self, **kwargs):
        docker("rm", "-fv", self.id)


class Collection:
    """Driver for the existing real Docker CLI, not the SDK runtime."""
    def __init__(self, root):
        self.root, self.starts = root, []

    def create(self, image, name, labels):
        label_args = [x for k, v in labels.items() for x in ("--label", f"{k}={v}")]
        cid = docker(
            "create", "--pull", "never", "--name", name, *label_args,
            "--runtime", "runc", "--network", "none", "--ipc", "private",
            "--cgroupns", "private", "--user", "65534:65534", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--mount", f"type=bind,source={self.root},target=/var/lib/gpustack,readonly",
            "-e", "NVIDIA_VISIBLE_DEVICES=void", "--entrypoint", "/bin/sh",
            image, "-ec",
            'for x in /dev/nvidia* /dev/infiniband /dev/kfd /dev/dri; '
            'do test ! -e "$x" || exit 1; done',
        )
        return Container(cid, self)


def verify(image, contract):
    work_key, component_key, _, _ = contract
    with tempfile.TemporaryDirectory(prefix="dot-reg-protected-bind.") as bind:
        policy = ProtectedProfile(image, 65534, 65534, (
            (bind, "/var/lib/gpustack", False),
        ))
        for fail in (True, False):
            name = f"dot-protected-registered-{uuid.uuid4().hex}"
            manifest_labels = {
                "gpustack.ai/model-instance-id": "8",
                "gpustack.ai/worker-id": "9",
                "gpustack.ai/restart-count": "2",
            }
            collection = Collection(bind)
            row = S(id=8, worker_id=9, restart_count=2, owner_principal_id=4,
                    group_id="group", spec_digest="spec", role="prefill",
                    draining_since=None, pd_revision_id=7, pid=10, state="starting")

            def active(**kwargs):
                assert kwargs == {"id": 8}
                return None if fail else S(plan=S(roles={"prefill": object()}))

            manager = S(
                _worker_id=9,
                _clientset=S(model_instances=S(get=lambda **kwargs: row,
                                              get_pd_execution_config=active)),
                _component_create_invalid=lambda *args: False,
            )
            candidate = RegisteredCandidate(
                8, 9, 2, name, 4, "group", "spec",
                tuple(Component(phase, phase, policy, {}) for phase in ("pause", "init", "run")),
            )
            publisher = RegisteredPublisher(collection, [candidate])
            owned = ()
            try:
                with patch("gpustack.native_prefill.registered_publisher._require_runtime_contract",
                           return_value=contract):
                    try:
                        owned = publisher.publish(
                            manager, row, S(worker_id=9, name=name),
                            S(name=name, namespace=None, labels=manifest_labels),
                            existing=[],
                        )
                    except ValueError:
                        assert fail and not collection.starts
                    else:
                        assert not fail and len(collection.starts) == 3
                        found = set(docker("ps", "-aq", "--no-trunc",
                                           "--filter", f"label={work_key}={name}").split())
                        assert found == {c.id for c in owned}
                        found_phases = set()
                        for c in owned:
                            assert c.wait(20)["StatusCode"] == 0
                            c.reload()
                            cfg = c.attrs["Config"]["Labels"]
                            found_phases.add(cfg[component_key])
                            assert all(cfg.get(k) == v for k, v in manifest_labels.items())
                        assert found_phases == {"pause", "init", "run"}
            finally:
                for container in owned:
                    container.remove()
            assert not docker("ps", "-aq", "--filter", f"label={work_key}={name}")
            print("missing active authority: no start, exact cleanup" if fail else
                  "three real Docker CPU roles discovered by runtime workload labels; no device nodes; exact cleanup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("image")
    parser.add_argument("runtime_labels", nargs=4)
    args = parser.parse_args()
    verify(args.image, tuple(args.runtime_labels))
