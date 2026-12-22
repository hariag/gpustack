"""Actual Worker launch entrypoints with only the runtime operation mocked."""

import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pydantic import ValidationError

from gpustack.schemas.models import ModelInstanceUpdate, ModelInstanceStateEnum, ModelInstanceWorkloadStateEnum
from gpustack.worker.organization_gpu_prelaunch import GPUWorkerPrelaunchDenied
from gpustack.worker.serve_manager import ServeManager


def assignment(worker, *, protected):
    return SimpleNamespace(
        id=20, role=None, worker_id=worker, group_id=None, restart_count=0,
        distributed_servers=None, state=ModelInstanceStateEnum.SCHEDULED,
        organization_gpu_launch_marker=SimpleNamespace(phase="pending") if protected else None,
    )


class ProtectedStartTest(unittest.TestCase):
    def test_legacy_and_subordinate_do_not_enter_spawn_with_pending_marker(self):
        for worker in (4, 77):
            with self.subTest(worker=worker):
                current = assignment(worker, protected=True)
                watched = assignment(worker, protected=False)
                fake = SimpleNamespace(
                    _worker_id=4,
                    _model_instance_start_lock=threading.RLock(),
                    _model_lifecycle_locks={},
                    _clientset=SimpleNamespace(model_instances=SimpleNamespace(get=Mock(return_value=current))),
                    _uses_group_recovery=Mock(return_value=False),
                    _handle_model_instance_launch_failure=Mock(),
                    _launch_model_instance=Mock(),
                )
                ServeManager._start_assigned_model_instance(fake, watched)
                fake._launch_model_instance.assert_not_called()
                self.assertIsInstance(
                    fake._handle_model_instance_launch_failure.call_args.args[1],
                    GPUWorkerPrelaunchDenied,
                )
                current.organization_gpu_launch_marker = None
                ServeManager._start_assigned_model_instance(fake, watched)
                fake._launch_model_instance.assert_called_once_with(watched)

    def test_managed_pending_never_calls_workload_create(self):
        current = assignment(4, protected=True)
        watched = assignment(4, protected=False)
        fake = SimpleNamespace(
            _clientset=SimpleNamespace(model_instances=SimpleNamespace(get=Mock(return_value=current))),
            _component_create_invalid=Mock(return_value=False),
            _handle_cpu_create_failure=Mock(return_value=False),
            _registered_workload_labels=Mock(return_value={}),
        )
        plan=SimpleNamespace(name="review-managed",labels={})
        item=SimpleNamespace(name=plan.name,component=None)
        states={plan.name:ModelInstanceWorkloadStateEnum.PENDING}
        with patch("gpustack.worker.serve_manager.create_workload") as runtime:
            with self.assertRaises(GPUWorkerPrelaunchDenied):
                ServeManager._create_registered_plans(fake,watched,[item],[plan],{plan.name:[]}, states)
            runtime.assert_not_called()
            current.organization_gpu_launch_marker=None
            self.assertTrue(
                ServeManager._create_registered_plans(fake,watched,[item],[plan],{plan.name:[]},states)
            )
            runtime.assert_called_once_with(plan)

    def test_request_model_never_takes_protected_marker(self):
        for field in ("organization_gpu_launch_marker","organization_gpu_launch_marker.phase"):
            with self.subTest(field=field), self.assertRaisesRegex(ValidationError,"Server-owned"):
                ModelInstanceUpdate.model_validate({field:None})
