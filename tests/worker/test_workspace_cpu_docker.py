import unittest

from gpustack.worker.workspace_cpu_docker import (
    _force_privilege_boundary,
    _matches_live_inspection,
    _reject_create_extras,
    workload_docker_contract,
)
from gpustack.worker.workspace_cpu_profile import CPUProfileRefused


class TestCPUPrivateDockerd(unittest.TestCase):
    def test_hooks_match_real_runtime(self):
        workload_docker_contract()

    def test_final_options_replace_unsafe_defaults(self):
        source = {"privileged": True, "runtime": "nvidia", "devices": ["/dev/nvidia0"]}
        checked = _force_privilege_boundary(source, "1000:1000")
        self.assertIs(source["privileged"], True)
        self.assertIs(checked["privileged"], False)
        self.assertEqual(checked["runtime"], "runc")
        self.assertEqual(checked["devices"], [])
        self.assertEqual(checked["cap_drop"], ["ALL"])
        self.assertEqual(checked["user"], "1000:1000")

    def test_approved_binds_match_exact_final_options(self):
        mounts = frozenset({("/approved/model", "/model")})
        safe_bind = {
            "Source": "/approved/model",
            "Target": "/model",
            "Type": "bind",
            "ReadOnly": True,
        }
        _reject_create_extras({"mounts": [safe_bind]}, mounts)
        for changes in (
            {"mounts": [dict(safe_bind, ReadOnly=False)]},
            {"mounts": [dict(safe_bind, Source="/dev")]},
            {"mounts": [safe_bind, safe_bind]},
            {"mounts": [safe_bind], "volumes_from": ["x"]},
            {"mounts": [safe_bind], "sysctls": {"x": "y"}},
        ):
            with self.subTest(changes=changes), self.assertRaises(CPUProfileRefused):
                _reject_create_extras(changes, mounts)

    def test_actual_options_must_be_safe_before_start(self):
        safe = {
            "Config": {"User": "1000:1000"},
            "HostConfig": {
                "Runtime": "runc",
                "Privileged": False,
                "ReadonlyRootfs": True,
                "IpcMode": "private",
                "PidMode": "",
                "CapDrop": ["ALL"],
                "SecurityOpt": ["no-new-privileges:true"],
            },
            "Mounts": [],
        }
        self.assertTrue(
            _matches_live_inspection(safe, user="1000:1000", mounts=frozenset())
        )
        for changes in (
            {"Privileged": True},
            {"Runtime": None},
            {"IpcMode": "host"},
            {"CapDrop": []},
            {"SecurityOpt": []},
            {"ReadonlyRootfs": False},
            {"DeviceRequests": ["x"]},
            {"DeviceCgroupRules": ["x"]},
        ):
            with self.subTest(changes=changes):
                bad = dict(safe, HostConfig=dict(safe["HostConfig"], **changes))
                self.assertFalse(
                    _matches_live_inspection(bad, user="1000:1000", mounts=frozenset())
                )
