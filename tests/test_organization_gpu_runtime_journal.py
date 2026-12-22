"""No-device local journal tests. No Docker or server connection."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import multiprocessing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from gpustack.worker.organization_gpu_runtime_journal import RuntimeLaunchJournal, RuntimeScope


A = "a" * 64
B = "b" * 64
SCOPE = RuntimeScope(7, 9, "pd-lease", 12, 1, "epoch-a", "daemon-a", 3, 13, "model-a", A)


def _abrupt_exit(path, state):
    journal = RuntimeLaunchJournal(path)
    if state == "create":
        journal.begin_create(SCOPE, "crash")
    else:
        journal.begin_start(SCOPE, "crash", A)
    os._exit(81)


class RuntimeLaunchJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name).resolve()
        self.journal = RuntimeLaunchJournal(self.path, initialize=True)
        self.journal.enroll_reviewed_scope(SCOPE)

    def _crash(self, phase):
        proc = multiprocessing.get_context("spawn").Process(
            target=_abrupt_exit, args=(self.path, phase),
        )
        proc.start()
        proc.join(12)
        if proc.is_alive():
            proc.kill()
            proc.join(5)
        self.assertEqual(proc.exitcode, 81)
        self.journal = RuntimeLaunchJournal(self.path)

    def test_crash_after_open_create_stays_uncertain(self):
        self._crash("create")
        self.journal.freeze(SCOPE, "fence")
        self.assertIsNone(self.journal.closed_inventory(SCOPE, "fence"))
        with self.assertRaises(ValueError):
            self.journal.begin_create(SCOPE, "another")

    def test_crash_after_open_start_stays_uncertain(self):
        self.journal.begin_create(SCOPE, "crash")
        self.journal.record_created(SCOPE, "crash", A)
        self._crash("start")
        self.journal.freeze(SCOPE, "fence")
        self.assertIsNone(self.journal.closed_inventory(SCOPE, "fence"))
        for other in (B, "tag:present"):
            with self.assertRaises(ValueError):
                self.journal.record_started(SCOPE, "crash", other)
        self.assertIsNone(self.journal.closed_inventory(SCOPE, "fence"))

    def test_create_late_result_must_be_journaled_but_start_stays_closed(self):
        self.journal.begin_create(SCOPE, "delayed")
        with self.assertRaises(sqlite3.IntegrityError):
            self.journal.begin_create(SCOPE, "delayed")
        self.journal.freeze(SCOPE, "fence")
        self.assertIsNone(self.journal.closed_inventory(SCOPE, "fence"))
        self.journal.record_created(SCOPE, "delayed", A)
        with self.assertRaises(ValueError):
            self.journal.begin_start(SCOPE, "delayed", A)
        self.assertEqual(self.journal.closed_inventory(SCOPE, "fence").object_ids, (A,))
        self.assertIsNone(self.journal.closed_inventory(SCOPE, "wrong"))
        with self.assertRaises(ValueError):
            self.journal.freeze(SCOPE, "wrong")

    def test_exact_start_terminal_and_duplicate_object_denial(self):
        self.journal.begin_create(SCOPE, "first")
        self.journal.record_created(SCOPE, "first", A)
        self.journal.begin_start(SCOPE, "first", A)
        self.journal.begin_create(SCOPE, "second")
        with self.assertRaises(sqlite3.IntegrityError):
            self.journal.record_created(SCOPE, "second", A)
        self.journal.record_created(SCOPE, "second", B)
        self.journal.freeze(SCOPE, "fence")
        self.assertIsNone(self.journal.closed_inventory(SCOPE, "fence"))
        self.journal.record_started(SCOPE, "first", A)
        actual = self.journal.closed_inventory(SCOPE, "fence")
        self.assertEqual(actual.object_ids, (A, B))
        self.assertEqual(self.journal.closed_inventory(SCOPE, "fence"), actual)

    def test_binding_refuses_replacement_and_missing_state(self):
        for changed in (
            replace(SCOPE, worker_epoch="new"), replace(SCOPE, daemon_id="foreign"),
            replace(SCOPE, worker_principal_id=77), replace(SCOPE, plan_digest=B),
            replace(SCOPE, lease_id="other"), replace(SCOPE, organization_id=8),
        ):
            with self.assertRaises(sqlite3.IntegrityError):
                self.journal.enroll_reviewed_scope(changed)
            with self.assertRaises(ValueError):
                self.journal.begin_create(changed, "new")
        with tempfile.TemporaryDirectory() as second:
            with self.assertRaises(ValueError):
                RuntimeLaunchJournal(Path(second).resolve())
        with self.assertRaises(FileExistsError):
            RuntimeLaunchJournal(self.path, initialize=True)

    def test_concurrent_freeze_excludes_opening_or_retains_unknown(self):
        def opening():
            try:
                self.journal.begin_create(SCOPE, "racing")
            except ValueError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(opening)
            b = pool.submit(self.journal.freeze, SCOPE, "fence")
            opened = a.result()
            b.result()
        self.assertIsNone(self.journal.closed_inventory(SCOPE, "fence"))
        with self.assertRaises(ValueError):
            self.journal.begin_create(SCOPE, "after")
        if opened:
            self.journal.record_created(SCOPE, "racing", A)
            self.assertEqual(self.journal.closed_inventory(SCOPE, "fence").object_ids, (A,))
        else:
            with self.assertRaises(ValueError):
                self.journal.record_created(SCOPE, "racing", A)
            self.assertIsNone(self.journal.closed_inventory(SCOPE, "fence"))


if __name__ == "__main__":
    unittest.main()
