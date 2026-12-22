"""Prove network owner/readback on an already isolated daemon."""

import argparse
import json
import subprocess
from dataclasses import replace

from gpustack.native_prefill.private_network import (
    NetworkScope,
    close_network,
    open_network,
)


def main(socket, docker_root, fixture_image=None):
    def call(*args):
        return subprocess.check_output(
            ["docker", "-H", socket, *args], text=True, timeout=15,
        ).strip()

    assert socket.startswith("unix:///tmp/dot-deeplink-private-net.")
    assert call("info", "--format", "{{.DockerRootDir}}") == docker_root

    class Network:
        def __init__(self, nid):
            self.id = nid
            self.attrs = {}

        def reload(self):
            self.attrs = json.loads(call("network", "inspect", self.id))[0]

        def remove(self):
            call("network", "rm", self.id)

    class Networks:
        def create(self, name, *, driver, internal, attachable, enable_ipv6, labels):
            assert internal and not attachable and not enable_ipv6
            assert len(labels) == 1
            (key, value), = labels.items()
            network = call("network", "create", "--driver", driver, "--internal",
                           "--label", f"{key}={value}", name)
            return Network(network)

        def get(self, nid):
            return Network(nid)

    scopes = NetworkScope(principal=11, model=12, group="experiment", restart=0, worker=13)
    collection = Networks()
    owned = open_network(collection, scopes)
    try:
        obj = collection.get(owned.id)
        obj.reload()
        owned.verify(obj.attrs)
        for key, value in (("Driver", "host"), ("Internal", False), ("Ingress", True),
                           ("Containers", {"unknown-role": {}})):
            try:
                owned.verify({**obj.attrs, key: value})
            except ValueError:
                pass
            else:
                raise AssertionError(key)
        try:
            replace(owned, scope=replace(scopes, principal=99)).verify(obj.attrs)
        except ValueError:
            pass
        else:
            raise AssertionError("foreign organization accepted")
        if fixture_image is not None:
            role_names = {"prefill", "decode"}
            labels = "gpustack.ai/protected-network-owner"
            cids = {}
            prefix = owned.name + "-"
            path = "/usr/local/bin/python"
            no_devices = (
                "import glob,os;"
                "assert not glob.glob('/dev/nvidia*');"
                "assert all(not os.path.exists(p) for p in "
                "('/dev/dri','/dev/infiniband','/dev/kfd'));"
            )
            serve = (
                no_devices +
                "from http.server import BaseHTTPRequestHandler,HTTPServer;exec(" +
                repr("class H(BaseHTTPRequestHandler):\n"
                     " def do_GET(self):\n"
                     "  self.send_response(200);self.end_headers();self.wfile.write(b'private-pd-cpu')") +
                ");HTTPServer(('0.0.0.0',8787),H).serve_forever()"
            )
            receive = (
                no_devices + "import urllib.request,time; body=None;exec(" +
                repr("for _ in range(20):\n"
                     " try:\n"
                     "  body=urllib.request.urlopen('http://" + prefix +
                     "prefill:8787/',timeout=.5).read(); break\n"
                     " except OSError: time.sleep(.1)") +
                ");assert body==b'private-pd-cpu';time.sleep(4)"
            )
            try:
                for role, command in (("prefill", serve), ("decode", receive)):
                    name = prefix+role
                    cid = call("create", "--pull", "never", "--name", name,
                               "--runtime", "runc", "--network", owned.id,
                               "--ipc", "private", "--cgroupns", "private",
                               "--user", "65534:65534", "--read-only",
                               "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                               "--label", f"{labels}={owned.scope.label()}",
                               "--label", f"{labels}-role={role}",
                               "-e", "NVIDIA_VISIBLE_DEVICES=void",
                               "--entrypoint", path, fixture_image, "-c", command)
                    cids[role] = cid
                for cid in cids.values():
                    call("start", cid)
                for role, cid in cids.items():
                    (container,) = json.loads(call("inspect", cid))
                    owned.verify_attachment(
                        container, container_id=cid, expected_role=role, allowed_roles=role_names,
                    )
                obj.reload()
                owned.verify(obj.attrs, cids.values())
                assert set(obj.attrs["Containers"]) == set(cids.values())
                assert call("wait", cids["decode"]) == "0"
                print("real CPU prefill/decode role fixture exchanged private HTTP; both exact endpoints; no published port")
            finally:
                for cid in reversed(tuple(cids.values())):
                    call("rm", "-fv", cid)
    finally:
        close_network(collection, owned)
    assert not call("network", "ls", "--filter", f"id={owned.id}", "-q")
    print("real isolated daemon internal bridge created/read back/removed; five adverse readbacks rejected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("socket")
    parser.add_argument("data_root")
    parser.add_argument("--fixture-image")
    args = parser.parse_args()
    main(args.socket, args.data_root, args.fixture_image)
