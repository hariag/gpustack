import unittest
from dataclasses import replace

from gpustack.scheduler.organization_gpu_launch_plan import (
    RuntimeGPU, RuntimeMember, RuntimePlacement, RequestedStart, verify_committed_gpu_launch,
)

GPU = RuntimeGPU(4, "worker-runtime-4", "gpu-4", 1024)
OTHER_GPU = RuntimeGPU(5, "worker-runtime-5", "gpu-5", 2048)
A = RuntimeMember(11, 2, 3, "model-revision", "prefill", 4, (GPU, OTHER_GPU))
B = replace(A, instance_id=12, role="decode", devices=(GPU,))
PLAN = RuntimePlacement(7, 8, 9, "lease", (A, B), 4096)
REQUEST = RequestedStart(11, 2, 3, "model-revision")


def attempt(*, sealed=PLAN, current=PLAN, request=REQUEST, actor=4, epoch="worker-runtime-4"):
    return verify_committed_gpu_launch(
        sealed=sealed, current=current, request=request, worker_id=actor, worker_epoch=epoch
    )


class LaunchPlanTest(unittest.TestCase):
    def test_same_cohort_canonical_and_only_actor_devices_returned(self):
        self.assertEqual(attempt(current=replace(PLAN, members=(B, A))), (GPU,))
        self.assertEqual(attempt(actor=5, epoch="worker-runtime-5"), (OTHER_GPU,))

    def test_absent_foreign_stale_or_changed_fail_closed(self):
        examples = [
            dict(sealed=None), dict(actor=31), dict(epoch="previous-worker-runtime"),
            dict(request=replace(REQUEST, restart_count=4)),
            dict(request=replace(REQUEST, allocation_generation=1)),
            dict(current=replace(PLAN, organization_id=19)),
            dict(current=replace(PLAN, cluster_id=21)),
            dict(current=replace(PLAN, lease_id="replacement")),
            dict(current=replace(PLAN, members=(A,), total_bytes=3072)),
            dict(current=replace(PLAN, members=(A, replace(B, model_incarnation="edited")))),
            dict(current=replace(PLAN, members=(A, replace(B, devices=(replace(GPU, reserved_bytes=1023),))), total_bytes=4095)),
            dict(current=replace(PLAN, members=(A, A), total_bytes=6144)),
        ]
        for case in examples:
            with self.subTest(case=case), self.assertRaises(ValueError):
                attempt(**case)
