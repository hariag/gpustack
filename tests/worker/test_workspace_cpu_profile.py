from dataclasses import replace
import unittest

from gpustack.worker.workspace_cpu_profile import (
    CPUEnrollment,
    CPUProfileRefused,
    CPUSchedule,
    check_cpu_runtime,
    check_cpu_schedule,
    cpu_execution_labels,
)

ENROLLMENT = CPUEnrollment(1, 2, 3, "sha256:" + "a" * 64)
PLACEMENT = CPUSchedule(1, 2, 3, 4, 5, 0, "Custom", None, (4,), False, False)


class TestCPUProfile(unittest.TestCase):
    def test_normal_routes_unchanged_while_off(self):
        old = replace(PLACEMENT, backend="vLLM", requests_accelerator=True)
        self.assertEqual(cpu_execution_labels(None, old), {})
        self.assertFalse(check_cpu_schedule(None, old))

    def test_enabled_matches_only_exact_standard_cpu_placement(self):
        self.assertTrue(check_cpu_schedule(ENROLLMENT, PLACEMENT))
        for changes in (
            {"model_id": 8},
            {"cluster_id": 1},
            {"organization_id": 2},
            {"worker_id": 7},
            {"instance_id": -1},
            {"restart_count": -2},
            {"role": "router"},
            {"role": "kv-conductor"},
            {"backend": "vLLM"},
            {"workers": (4, 5)},
            {"requests_accelerator": True},
            {"requests_host_devices": True},
        ):
            with self.subTest(changes=changes), self.assertRaises(CPUProfileRefused):
                check_cpu_schedule(ENROLLMENT, replace(PLACEMENT, **changes))

    def test_actual_runtime_has_to_match(self):
        spec = {
            "Image": ENROLLMENT.image_id,
            "Config": {"Labels": cpu_execution_labels(ENROLLMENT, PLACEMENT)},
            "HostConfig": {
                "Runtime": "runc",
                "Privileged": False,
                "PidMode": "",
                "IpcMode": "private",
            },
        }
        self.assertTrue(check_cpu_runtime(ENROLLMENT, PLACEMENT, spec))
        for changes in (
            {"Privileged": True},
            {"Privileged": None},
            {"Runtime": "nvidia"},
            {"DeviceRequests": [{}]},
            {"Devices": [{}]},
            {"DeviceCgroupRules": ["x"]},
            {"PidMode": "host"},
            {"IpcMode": "host"},
        ):
            with self.subTest(changes=changes):
                self.assertFalse(
                    check_cpu_runtime(
                        ENROLLMENT,
                        PLACEMENT,
                        {**spec, "HostConfig": {**spec["HostConfig"], **changes}},
                    )
                )
        self.assertFalse(
            check_cpu_runtime(ENROLLMENT, replace(PLACEMENT, restart_count=1), spec)
        )
        self.assertFalse(
            check_cpu_runtime(ENROLLMENT, PLACEMENT, {**spec, "Image": "other"})
        )
