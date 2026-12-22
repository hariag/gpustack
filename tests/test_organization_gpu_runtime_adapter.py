"""Synthetic Docker capability against the actual durable SQLite journal."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import threading
import unittest

from gpustack.worker.organization_gpu_runtime_journal import RuntimeLaunchJournal, RuntimeScope
from gpustack.worker.organization_gpu_runtime_adapter import (
    ExactInspection,
    ExactState,
    ReviewedManagedDocker,
    RuntimeIdentity,
)

A = "a" * 64
B = "b" * 64
SCOPE = RuntimeScope(7, 9, "lease", 12, 2, "epoch", "daemon", 13, 17, "incarnation", B)


class SyntheticDocker:
    def __init__(self):
        self.peer = RuntimeIdentity("daemon", 13, 17, "epoch")
        self.objects = {}
        self.create_hook = lambda: None
        self.start_hook = lambda: None
        self.next_id = A
        self.overrides = {}
        self.calls = []

    def identity(self):
        return self.peer

    def create_only(self, scope):
        self.calls.append(("create", self.next_id))
        self.objects[self.next_id] = ExactInspection(ExactState.CREATED, self.next_id, scope)
        self.create_hook()
        return self.next_id

    def inspect_exact(self, object_id):
        self.calls.append(("inspect", object_id))
        return self.overrides.get(
            object_id,
            self.objects.get(object_id, ExactInspection(ExactState.NOT_FOUND, object_id, None)),
        )

    def start_exact(self, object_id):
        self.calls.append(("start", object_id))
        item = self.objects[object_id]
        self.objects[object_id] = replace(item, state=ExactState.RUNNING)
        self.start_hook()


class ReviewedManagedDockerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.journal = RuntimeLaunchJournal(Path(tmp.name).resolve(), initialize=True)
        self.journal.enroll_reviewed_scope(SCOPE)
        self.peer = SyntheticDocker()
        self.adapter = ReviewedManagedDocker(scope=SCOPE, journal=self.journal, docker=self.peer)

    def test_runtime_positive_synthetic_then_exact_absent(self):
        self.assertEqual(self.adapter.create(attempt="one"), A)
        self.adapter.start(attempt="one", object_id=A)
        self.adapter.freeze(fence_id="f")
        self.assertIsNone(self.adapter.observe_closed_absence(fence_id="f"))
        self.peer.objects[A] = replace(self.peer.objects[A], state=ExactState.PRESENT_OTHER)
        self.assertIsNone(self.adapter.observe_closed_absence(fence_id="f"))
        del self.peer.objects[A]
        self.assertIsNone(self.adapter.observe_closed_absence(fence_id="other"))
        result = self.adapter.observe_closed_absence(fence_id="f")
        self.assertEqual(result.scope, SCOPE)
        self.assertEqual(result.object_ids, (A,))
        self.assertEqual(result.fence_id, "f")

    def test_timeout_after_create_has_no_retry_or_absence(self):
        def fail():
            raise TimeoutError("synthetic after mutation")
        self.peer.create_hook = fail
        with self.assertRaises(TimeoutError):
            self.adapter.create(attempt="one")
        with self.assertRaises(sqlite3.IntegrityError):
            self.adapter.create(attempt="one")
        self.adapter.freeze(fence_id="f")
        del self.peer.objects[A]
        self.assertIsNone(self.adapter.observe_closed_absence(fence_id="f"))
        self.assertEqual(self.peer.calls.count(("create", A)), 1)

    def test_start_timeout_is_open_even_if_exact_id_vanishes(self):
        def fail():
            raise TimeoutError("synthetic after mutation")
        self.adapter.create(attempt="one")
        self.peer.start_hook = fail
        with self.assertRaises(TimeoutError):
            self.adapter.start(attempt="one", object_id=A)
        self.adapter.freeze(fence_id="f")
        del self.peer.objects[A]
        self.assertIsNone(self.adapter.observe_closed_absence(fence_id="f"))

    def test_inflight_create_freeze_accounts_object_but_cannot_start(self):
        entered, resume = threading.Event(), threading.Event()
        def barrier():
            entered.set()
            if not resume.wait(5):
                raise TimeoutError("test barrier")
        self.peer.create_hook = barrier
        with ThreadPoolExecutor(max_workers=1) as pool:
            creating = pool.submit(self.adapter.create, attempt="one")
            try:
                self.assertTrue(entered.wait(3))
                self.adapter.freeze(fence_id="f")
                self.assertIsNone(self.adapter.observe_closed_absence(fence_id="f"))
            finally:
                resume.set()
            self.assertEqual(creating.result(), A)
        with self.assertRaises(ValueError):
            self.adapter.start(attempt="one", object_id=A)
        self.assertNotIn(("start", A), self.peer.calls)
        self.assertIsNone(self.adapter.observe_closed_absence(fence_id="f"))
        del self.peer.objects[A]
        self.assertEqual(self.adapter.observe_closed_absence(fence_id="f").object_ids, (A,))

    def test_scope_id_and_daemon_epoch_are_checked_before_admission(self):
        normal = self.peer.peer
        for identity in (
            replace(normal, daemon_id="foreign"), replace(normal, worker_epoch="stale"),
            replace(normal, worker_principal_id=77), replace(normal, worker_id=99),
        ):
            self.peer.peer = identity
            with self.assertRaises(ValueError):
                self.adapter.create(attempt="one")
        self.assertEqual(self.peer.calls, [])
        self.peer.peer = normal
        self.adapter.create(attempt="one")
        self.peer.overrides[A] = ExactInspection(ExactState.CREATED, A, replace(SCOPE, plan_digest=A))
        with self.assertRaises(ValueError):
            self.adapter.start(attempt="one", object_id=A)
        with self.assertRaises(ValueError):
            self.adapter.start(attempt="one", object_id="reused-name")
        self.assertNotIn(("start", A), self.peer.calls)

    def test_partial_uncertain_and_mismatched_inspections_do_not_prove_absence(self):
        self.adapter.create(attempt="one")
        self.peer.next_id = B
        self.adapter.create(attempt="two")
        self.adapter.freeze(fence_id="f")
        del self.peer.objects[A]
        self.assertIsNone(self.adapter.observe_closed_absence(fence_id="f"))
        self.peer.overrides[B] = ExactInspection(ExactState.UNKNOWN, B, None)
        self.assertIsNone(self.adapter.observe_closed_absence(fence_id="f"))
        self.peer.overrides[B] = ExactInspection(ExactState.NOT_FOUND, A, None)
        with self.assertRaises(ValueError):
            self.adapter.observe_closed_absence(fence_id="f")
        self.peer.overrides[B] = ExactInspection(ExactState.NOT_FOUND, B, SCOPE)
        self.assertIsNone(self.adapter.observe_closed_absence(fence_id="f"))
        self.peer.peer = replace(self.peer.peer, worker_epoch="revoked")
        with self.assertRaises(ValueError):
            self.adapter.observe_closed_absence(fence_id="f")


if __name__ == "__main__":
    unittest.main()
