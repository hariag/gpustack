from types import SimpleNamespace
import unittest
from unittest.mock import patch

from docker.errors import APIError, NotFound
from requests import Response

from gpustack_runtime.deployer import Container
from gpustack_runtime.deployer.__types__ import ContainerProfileEnum, ContainerRestartPolicyEnum
from gpustack_runtime.deployer.docker import DockerDeployer, DockerWorkloadPlan
from gpustack_runtime.deployer.protected_docker import ProtectedDockerCapability

IMAGE = "sha256:" + "a" * 64


def fault(kind, code):
    r = Response()
    r.status_code = code
    return kind("synthetic", response=r)


class Peer:
    def __init__(self):
        self.calls = []
        self.by_id = {}
        self.api = self
        self.containers = self
        self.images = SimpleNamespace(get=lambda image: SimpleNamespace(id=image))
        self.fail_create = False
        self.fail_start = False
        self.bad_inspection = None

    def get(self, name):
        self.calls.append(("name", name))
        raise fault(NotFound, 404)

    def create(self, *, image, detach, **kw):
        ident = f"{len(self.by_id)+1:064x}"
        self.calls.append(("create", ident))
        self.by_id[ident] = {"Id": ident, "Image": image, "State": {"Status": "created"}}
        if self.fail_create:
            raise TimeoutError("unknown result")
        return SimpleNamespace(id=ident, status="created")

    def inspect_container(self, ident):
        self.calls.append(("inspect", ident))
        if self.bad_inspection:
            raise self.bad_inspection
        if ident not in self.by_id:
            raise fault(NotFound, 404)
        return self.by_id[ident]

    def start(self, ident):
        self.calls.append(("start", ident))
        self.by_id[ident]["State"]["Status"] = "running"
        if self.fail_start:
            raise TimeoutError("unknown result")

    def stop(self, ident, *, timeout):
        self.calls.append(("stop", ident))
        self.by_id[ident]["State"]["Status"] = "exited"

    def remove_container(self, ident):
        self.calls.append(("remove", ident))
        del self.by_id[ident]


class Hooks:
    def __init__(self, expected):
        self.expected = expected
        self.open = []
        self.ids = {}
        self.closed = False

    def verify_binding(self, client):
        if self.expected is not client:
            raise ValueError("different peer")

    def verify_workload(self, workload):
        if not workload.name or not workload.containers:
            raise ValueError("not approved")

    def open_create(self, component, image, detach, options):
        if self.closed:
            raise ValueError("frozen")
        self.open.append(component)
        self.expected.calls.append(("open-create", component))
        return component

    def record_created(self, ticket, ident, attrs):
        self.open.remove(ticket)
        self.ids[ident] = ticket
        self.expected.calls.append(("record-created", ticket))

    def open_start(self, ident, attrs):
        if self.closed or ident not in self.ids:
            raise ValueError("frozen or unknown id")
        role = self.ids[ident]
        self.open.append(role)
        self.expected.calls.append(("open-start", role))
        return role

    def record_running(self, ticket, ident, attrs):
        self.open.remove(ticket)
        self.expected.calls.append(("record-running", ticket))

    def verify_closed_object(self, ident):
        if not self.closed or self.open or ident not in self.ids:
            raise ValueError("unresolved stop")


def plan(restart=ContainerRestartPolicyEnum.NEVER):
    return DockerWorkloadPlan(
        name="review-synthetic", pause_image=IMAGE,
        containers=[
            Container(image=IMAGE,name="starter",profile=ContainerProfileEnum.INIT),
            Container(image=IMAGE,name="model",restart_policy=restart),
        ],
    )


class Probe(unittest.TestCase):
    def setUp(self):
        self.peer = Peer()
        self.hooks = Hooks(self.peer)
        self.cap = ProtectedDockerCapability(self.peer, self.hooks)
        self.deployer = DockerDeployer(protected_capability=self.cap)

    def test_native_pause_init_run_and_closed_exact(self):
        with patch.object(DockerDeployer, "is_supported", side_effect=AssertionError("no stock target")):
            self.deployer.create(plan(), async_mode=False)
        calls = self.peer.calls
        self.assertEqual([v for op,v in calls if op=="open-create"], ["pause","init","run"])
        self.assertEqual([v for op,v in calls if op=="open-start"], ["pause","init","run"])
        self.assertEqual([v for op,v in calls if op=="record-running"], ["pause","init","run"])
        self.assertFalse([v for op,v in calls if op=="name"])
        self.hooks.closed = True
        ident = next(iter(self.hooks.ids))
        self.assertTrue(self.cap.remove_closed_exact(ident))
        self.assertEqual([v for op,v in calls if op=="remove"], [ident])

    def test_native_policy_failure_before_any_create(self):
        with self.assertRaises(ValueError):
            self.deployer.create(plan(ContainerRestartPolicyEnum.ALWAYS), async_mode=False)
        self.assertFalse(self.peer.calls)
        suspect = plan()
        suspect.containers[1].checks = [SimpleNamespace(teardown=True)]
        with self.assertRaises(ValueError):
            self.deployer.create(suspect, async_mode=False)
        self.assertFalse(self.peer.calls)

    def test_uncertain_create_and_start_remain_open(self):
        self.peer.fail_create = True
        with self.assertRaises(TimeoutError):
            self.deployer.create(plan(), async_mode=False)
        self.assertEqual(self.hooks.open, ["pause"])
        self.peer = Peer()
        self.hooks = Hooks(self.peer)
        self.cap = ProtectedDockerCapability(self.peer, self.hooks)
        self.peer.fail_start = True
        with self.assertRaises(TimeoutError):
            DockerDeployer(protected_capability=self.cap).create(plan(), async_mode=False)
        self.assertEqual(self.hooks.open, ["pause"])
        self.hooks.closed = True
        with self.assertRaises(ValueError):
            self.cap.inspect_closed_exact(next(iter(self.hooks.ids)))

    def test_only_exact_definitive_404_and_closed_inventory(self):
        self.deployer.create(plan(), async_mode=False)
        self.hooks.closed = True
        ident = next(iter(self.hooks.ids))
        for error in (fault(APIError,403), fault(APIError,503), fault(NotFound,503), TimeoutError()):
            self.peer.bad_inspection = error
            with self.assertRaises(type(error)):
                self.cap.inspect_closed_exact(ident)
        self.peer.bad_inspection = None
        with self.assertRaises(ValueError):
            self.cap.inspect_closed_exact("visible-name")

    def test_stock_deployer_without_capability_uses_normal_client(self):
        with patch.object(DockerDeployer,"_get_client", return_value=self.peer) as old:
            deployer = DockerDeployer()
        old.assert_called_once()
        self.assertIsNone(deployer._protected_capability)
        deployer._create_exact_or_regular("run", IMAGE, True, {"name":"stock"})
        self.assertEqual([i for i,_ in self.peer.calls], ["create"])


if __name__ == "__main__":
    unittest.main()
