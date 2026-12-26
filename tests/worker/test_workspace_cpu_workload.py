from dataclasses import replace
import unittest

from gpustack_runtime.deployer import (
    Container,
    ContainerExecution,
    ContainerMount,
    ContainerMountModeEnum,
    ContainerMountVolume,
    WorkloadPlan,
)

from gpustack.worker.workspace_cpu_profile import (
    CPUEnrollment,
    CPUProfileRefused,
    CPUSchedule,
)
from gpustack.worker.workspace_cpu_workload import (
    PrivateDockerPolicy,
    ProtectedPayload,
    restrict_cpu_workload,
)

ENROLLMENT = CPUEnrollment(1, 2, 3, "sha256:" + "a" * 64)
PLACEMENT = CPUSchedule(1, 2, 3, 4, 5, 0, "Custom", None, (4,), False, False)


HOST = "/opt/approved-assets/engine"
TARGET = "/opt/model-engine"
MOUNT = ContainerMount(
    path=TARGET,
    mode=ContainerMountModeEnum.ROX,
    volume=ContainerMountVolume(host_path=HOST),
)
PAYLOAD = ProtectedPayload(1000, 1000, frozenset({(HOST, TARGET)}))
RUNTIME = PrivateDockerPolicy("runc", False, True, ENROLLMENT.image_id)
WORKLOAD = WorkloadPlan(
    name="test-cpu",
    host_network=True,
    containers=[
        Container(
            name="engine",
            image="test-image-name",
            mounts=[MOUNT],
            resources={"cpu": 1, "memory": 1024},
            execution=ContainerExecution(
                privileged=True, command=["/opt/model-engine/bin"]
            ),
        )
    ],
)


class TestCPUWorkload(unittest.TestCase):
    @staticmethod
    def restrict(
        workload=WORKLOAD, runtime=RUNTIME, payload=PAYLOAD, enrollment=ENROLLMENT
    ):
        return restrict_cpu_workload(
            workload,
            enrollment=enrollment,
            placement=PLACEMENT,
            runtime=runtime,
            payload=payload,
        )

    def test_disabled_returns_legacy_unmodified(self):
        result = self.restrict(enrollment=None)
        self.assertIs(result, WORKLOAD)
        self.assertTrue(result.containers[0].execution.privileged)

    def test_conforms_using_actual_runtime_types(self):
        result = self.restrict()
        spec = result.containers[0]
        self.assertTrue(WORKLOAD.containers[0].execution.privileged)
        self.assertFalse(spec.execution.privileged)
        self.assertTrue(spec.execution.readonly_rootfs)
        self.assertEqual(spec.execution.capabilities.drop, ["ALL"])
        self.assertEqual(spec.execution.run_as_user, 1000)
        self.assertEqual(spec.image, ENROLLMENT.image_id)
        self.assertEqual(spec.image_pull_policy.value, "Never")
        self.assertEqual(result.labels["gpustack.ai/worker-id"], "4")

    def test_refuses_non_dedicated_runtime_or_mutable_image(self):
        for changes in (
            {"mirroring_enabled": True},
            {"default_runtime": "nvidia"},
            {"dedicated_loopback": False},
            {"resolved_local_image": "sha256:other"},
        ):
            with self.subTest(changes=changes), self.assertRaises(CPUProfileRefused):
                self.restrict(runtime=replace(RUNTIME, **changes))

    def test_refuses_host_access_or_multiple_containers(self):
        for changes in (
            {"host_ipc": True},
            {"host_pid": True},
            {"pid_shared": True},
            {"instance_type": "gpu"},
            {"fs_group": 0},
            {"containers": WORKLOAD.containers * 2},
        ):
            with self.subTest(changes=changes), self.assertRaises(CPUProfileRefused):
                self.restrict(workload=replace(WORKLOAD, **changes))

    def test_refuses_device_or_unapproved_bind(self):
        container = WORKLOAD.containers[0]
        for changes in (
            {"rdma": True},
            {"resources": {"nvidia.com/gpu": 1}},
            {"mounts": [replace(MOUNT, mode=ContainerMountModeEnum.RWX)]},
            {"mounts": [replace(MOUNT, path="/dev")]},
            {"mounts": [replace(MOUNT, subpath="different")]},
            {"mounts": []},
        ):
            with self.subTest(changes=changes), self.assertRaises(CPUProfileRefused):
                self.restrict(
                    workload=replace(
                        WORKLOAD, containers=[replace(container, **changes)]
                    )
                )

    def test_refuses_root(self):
        with self.assertRaises(CPUProfileRefused):
            self.restrict(payload=replace(PAYLOAD, run_as_user=0))
