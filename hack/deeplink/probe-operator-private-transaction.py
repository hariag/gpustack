"""Actual CPU Docker readback and cleanup on the team's isolated daemon only."""

import argparse
from dataclasses import replace
import json
import subprocess

from gpustack.native_prefill.operator_network_gate import OperatorNetworkGate
from gpustack.native_prefill.private_network import NetworkScope, close_network, open_network
from gpustack.native_prefill.protected_docker import Component, create_verified
from gpustack.native_prefill.protected_profile import ProtectedProfile


def main(socket, docker_root, image):
    def run(*args):
        return subprocess.check_output(
            ["docker", "-H", socket, *args], text=True, timeout=14
        ).strip()

    assert socket.startswith("unix:///tmp/dot-deeplink-private-net.")
    assert run("info", "--format", "{{.DockerRootDir}}") == docker_root

    class Object:
        def __init__(self, resource, exact_id):
            self.resource = resource
            self.id = exact_id
            self.attrs = {}

        def reload(self):
            self.attrs, = json.loads(run(self.resource, "inspect", self.id))

        def remove(self, *, force=False, v=False):
            flags = ["-fv"] if force and v else []
            run(self.resource, "rm", *flags, self.id)

        def start(self):
            starts.append(self.id)
            run("container", "start", self.id)

    class Networks:
        def create(self, name, *, driver, internal, attachable, enable_ipv6, labels):
            assert internal and not attachable and not enable_ipv6
            (key, value), = labels.items()
            return Object("network", run("network", "create", "--internal", "--driver",
                                          driver, "--label", f"{key}={value}", name))

        def get(self, exact_id):
            return Object("network", exact_id)

    class Containers:
        def create(self, img, *, name, runtime, network_mode, ipc_mode, cgroupns,
                   user, read_only, cap_drop, security_opt, labels, entrypoint, command):
            assert read_only and cap_drop == ["ALL"] and security_opt == ["no-new-privileges"]
            opts = []
            for k, v in labels.items():
                opts.extend(["--label", f"{k}={v}"])
            exact_id = run("container", "create", "--pull", "never", "--name", name,
                           "--runtime", runtime, "--network", network_mode, "--ipc",
                           ipc_mode, "--cgroupns", cgroupns, "--user", user,
                           "--read-only", "--cap-drop", "ALL", "--security-opt",
                           "no-new-privileges", "-e", "NVIDIA_VISIBLE_DEVICES=void",
                           "--entrypoint", entrypoint, *opts, img, *command)
            created.append(exact_id)
            return Object("container", exact_id)

    networks, containers = Networks(), Containers()
    for scenario in ("pass", "bad-prestart-binding", "denied-by-start-authority"):
        owner = open_network(networks, NetworkScope(11, 12, "approved-fixture", 1, 13))
        args = owner.name + "-"
        gate = OperatorNetworkGate(owner, networks, {args+"p": "prefill", args+"d": "decode"})
        checks = (
            "from pathlib import Path; assert not any(x.name.startswith("
            "('nvidia','kfd','dri','infiniband')) for x in Path('/dev').iterdir());"
        )
        serve = checks + (
            "from http.server import HTTPServer,BaseHTTPRequestHandler;exec("
            + repr("class H(BaseHTTPRequestHandler):\n def do_GET(self):\n"
                   "  self.send_response(200);self.end_headers();self.wfile.write(b'scoped-cpu')") +
            ");HTTPServer(('0.0.0.0',8787),H).serve_forever()"
        )
        receive = checks + (
            "import time, urllib.request; time.sleep(.2);"
            f"assert urllib.request.urlopen('http://{args}p:8787/',timeout=2).read()==b'scoped-cpu';"
            "print('SCOPED_PRIVATE_HTTP_READBACK',flush=True); time.sleep(2)"
        )
        starts, created = [], []
        policy = ProtectedProfile(image, 65534, 65534, ())
        components = tuple(gate.attach(Component(name, "run", policy, {
            "runtime": "runc", "network_mode": "none", "ipc_mode": "private",
            "cgroupns": "private", "user": "65534:65534", "read_only": True,
            "cap_drop": ["ALL"], "security_opt": ["no-new-privileges"],
            "entrypoint": "/usr/local/bin/python", "command": ["-c", command],
        })) for name, command in ((args+"p", serve), (args+"d", receive)))

        def before_start():
            if scenario == "denied-by-start-authority" and len(starts) == 1:
                raise ValueError("actor withdrawn between starts")

        objects = ()
        try:
            if scenario == "bad-prestart-binding":
                tail = components[-1]
                labels = dict(tail.create_options["labels"])
                role_key, = [k for k in labels if k.endswith("-role")]
                labels[role_key] = "prefill"
                components = (*components[:-1], replace(tail, create_options={
                    **tail.create_options, "labels": labels,
                }))
            try:
                objects = create_verified(
                    containers, components, after_init=lambda _: None,
                    before_start=before_start, network_gate=gate,
                )
                assert scenario == "pass"
                assert run("container", "wait", objects[-1].id) == "0"
                assert "SCOPED_PRIVATE_HTTP_READBACK" in run("container", "logs", objects[-1].id)
                assert len(starts) == 2
            except ValueError:
                assert scenario != "pass"
                assert len(created) == 2
                assert len(starts) == (0 if scenario == "bad-prestart-binding" else 1)
        finally:
            for obj in reversed(objects):
                obj.remove(force=True, v=True)
            assert not any(run("container", "ls", "-aq", "--filter", f"id={cid}") for cid in created)
            close_network(networks, owner)
        assert not run("network", "ls", "-q", "--filter", f"id={owner.id}")
        print(f"REAL_OPERATOR_PRIVATE_CPU_TRANSACTION {scenario} starts={len(starts)} cleanup=exact")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("socket")
    parser.add_argument("data_root")
    parser.add_argument("--fixture-image", required=True)
    args = parser.parse_args()
    main(args.socket, args.data_root, args.fixture_image)
