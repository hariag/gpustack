"""Run only against the fresh PostgreSQL socket created by the pilot fixture."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hmac
import os
from pathlib import Path
from threading import Barrier, Event
from time import monotonic, sleep
import unittest
from uuid import UUID, uuid4

from gpustack.server.workspace_usage_journal import (
    EngineEvidence,
    JournalConflict,
    StreamOutcome,
    UsageAttempt,
    UsageIntent,
    WorkspaceUsageJournal,
)


def _mac(tag: bytes) -> bytes:
    return hmac.digest(b"synthetic-workspace-usage-pilot-only", tag, "sha256")


def _connect():
    import psycopg2

    path = Path(os.environ["WORKSPACE_USAGE_PILOT_SOCKET"])
    if not path.is_absolute() or path.name != "pgsock" or not path.is_dir():
        raise ValueError("expected only a disposable Unix socket directory")
    return psycopg2.connect(
        host=str(path),
        dbname="workspace_usage_fixture",
        user=os.environ["WORKSPACE_USAGE_PILOT_USER"],
        connect_timeout=4,
        options="-c role=workspace_usage_fixture_writer -c statement_timeout=5000",
        application_name="workspace_usage_fixture_test",
    )


def _intent():
    return UsageIntent(uuid4(), 101, 201, uuid4(), 301, 202, _mac(b"request"))


def _attempt(intent=None):
    return UsageAttempt(intent or _intent(), uuid4(), (11, 22, 33, 44, 55))


def _evidence():
    return EngineEvidence(_mac(b"raw-eof-bound-synthetic"), 23, 5, 28, None, "stop")


def _wait_for_lock(waiter, blocker):
    observer = _connect()
    try:
        with observer.cursor() as cursor:
            deadline = monotonic() + 2
            while monotonic() < deadline:
                cursor.execute("SELECT pg_blocking_pids(%s)", (waiter,))
                if blocker in cursor.fetchone()[0]:
                    return True
                sleep(0.01)
            return False
    finally:
        observer.close()


class ValuesTest(unittest.TestCase):
    def test_invalid_shapes_do_not_enter_the_database(self):
        intent = _intent()
        values = (
            dict(actor=True),
            dict(consumer=0),
            dict(route=-1),
            dict(route_owner=1 << 63),
            dict(realm=UUID(int=0)),
            dict(request_mac=b"short"),
        )
        for patch in values:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                replace(intent, **patch)
        for patch in (
            dict(placement=(1, 1, 1, True, 1)),
            dict(placement=[1, 1, 1, 1, 1]),
            dict(attempt_id=intent.operation_key),
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                replace(_attempt(intent), **patch)
        for patch in (
            dict(input_tokens=0, total_tokens=5),
            dict(output_tokens=True),
            dict(total_tokens=29),
            dict(cached_input_tokens=24),
            dict(finish_reason="content_filter"),
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                replace(_evidence(), **patch)


@unittest.skipUnless(
    os.getenv("WORKSPACE_USAGE_PILOT_SOCKET"), "dedicated PG fixture only"
)
class PostgreSQLJournalTest(unittest.TestCase):
    def setUp(self):
        self.store = WorkspaceUsageJournal(_connect)

    def rows(self, intent):
        conn = _connect()
        try:
            with conn.cursor() as cur:
                key = intent.key
                where = (
                    " WHERE realm=%s AND actor=%s AND consumer=%s AND operation_key=%s"
                )
                cur.execute(
                    "SELECT input_tokens, output_tokens, total_tokens, cached_input_tokens "
                    "FROM workspace_usage_pilot.engine_terminal" + where,
                    key,
                )
                usage = cur.fetchall()
                cur.execute(
                    "SELECT outcome FROM workspace_usage_pilot.stream_outcome" + where,
                    key,
                )
                return usage, cur.fetchall()
        finally:
            conn.close()

    def test_replay_retains_original_attempt_even_after_placement_changes(self):
        original = _attempt()
        self.assertTrue(self.store.reserve(original).created)
        alternative = replace(original, placement=(1, 2, 3, 4, 5), attempt_id=uuid4())
        again = self.store.reserve(alternative)
        self.assertFalse(again.created)
        self.assertEqual(again.attempt, original)
        with self.assertRaises(JournalConflict):
            self.store.record_engine(alternative, _evidence())

    def test_changed_route_owner_route_or_payload_is_not_a_replay(self):
        original = _attempt()
        self.store.reserve(original)
        for update in (
            dict(route_owner=999),
            dict(route=999),
            dict(request_mac=_mac(b"new request")),
        ):
            with self.assertRaises(JournalConflict):
                self.store.reserve(_attempt(replace(original.intent, **update)))
        self.assertEqual(self.store.reserve(original).attempt, original)

    def test_wrong_scope_cannot_read_or_attach_to_another_receipt(self):
        original = _attempt()
        self.store.reserve(original)
        self.store.record_engine(original, _evidence())
        for update in (
            dict(realm=uuid4()),
            dict(actor=999),
            dict(consumer=999),
            dict(operation_key=uuid4()),
        ):
            foreign = _attempt(replace(original.intent, **update))
            self.assertEqual(self.rows(foreign.intent), ([], []))
            with self.assertRaises(JournalConflict):
                self.store.record_engine(foreign, _evidence())
            with self.assertRaises(JournalConflict):
                self.store.record_outcome(foreign, StreamOutcome.ASGI_SENT)
        self.assertEqual(self.rows(original.intent), ([(23, 5, 28, None)], []))

    def test_same_operation_uuid_is_distinct_for_another_consumer(self):
        first = _attempt()
        second = _attempt(replace(first.intent, consumer=999))
        self.assertTrue(self.store.reserve(first).created)
        self.assertTrue(self.store.reserve(second).created)
        self.store.record_engine(first, _evidence())
        self.store.record_engine(second, replace(_evidence(), cached_input_tokens=0))
        self.assertEqual(self.rows(first.intent), ([(23, 5, 28, None)], []))
        self.assertEqual(self.rows(second.intent), ([(23, 5, 28, 0)], []))

    def test_different_verified_terminal_cannot_replace_original(self):
        original = _attempt()
        self.store.reserve(original)
        evidence = _evidence()
        self.assertTrue(self.store.record_engine(original, evidence))
        self.assertFalse(self.store.record_engine(original, evidence))
        for other in (
            replace(evidence, finish_reason="length"),
            replace(evidence, evidence_mac=_mac(b"not the same observation")),
            replace(evidence, cached_input_tokens=0),
        ):
            with self.assertRaises(JournalConflict):
                self.store.record_engine(original, other)
        self.assertEqual(self.rows(original.intent), ([(23, 5, 28, None)], []))

    def test_partial_or_withheld_does_not_become_sent_or_zero_usage(self):
        partial = _attempt()
        self.store.reserve(partial)
        with self.assertRaises(JournalConflict):
            self.store.record_outcome(partial, StreamOutcome.ASGI_SENT)
        self.assertTrue(self.store.record_outcome(partial, StreamOutcome.INCOMPLETE))
        self.assertEqual(self.rows(partial.intent), ([], [("incomplete",)]))
        # Terminal worker evidence may be reconciled later if independently
        # verified. The original uncertain delivery stays immutable.
        self.assertTrue(self.store.record_engine(partial, _evidence()))
        with self.assertRaises(JournalConflict):
            self.store.record_outcome(partial, StreamOutcome.ASGI_SENT)
        self.assertEqual(
            self.rows(partial.intent), ([(23, 5, 28, None)], [("incomplete",)])
        )
        withheld = _attempt()
        self.store.reserve(withheld)
        self.store.record_engine(withheld, _evidence())
        self.assertTrue(self.store.record_outcome(withheld, StreamOutcome.WITHHELD))
        self.assertFalse(self.store.record_outcome(withheld, StreamOutcome.WITHHELD))
        self.assertEqual(
            self.rows(withheld.intent), ([(23, 5, 28, None)], [("withheld",)])
        )

    def test_observed_server_send_is_separate_from_engine(self):
        attempt = _attempt()
        self.store.reserve(attempt)
        self.store.record_engine(attempt, _evidence())
        self.assertTrue(self.store.record_outcome(attempt, StreamOutcome.ASGI_SENT))
        self.assertFalse(self.store.record_outcome(attempt, StreamOutcome.ASGI_SENT))
        self.assertEqual(
            self.rows(attempt.intent), ([(23, 5, 28, None)], [("asgi_sent",)])
        )

    def test_two_connections_can_claim_once_and_commit_one_terminal(self):
        intents = [_intent() for _ in range(4)]
        for intent in intents:
            pair = tuple(_attempt(intent) for _ in range(2))
            reserve_now = Barrier(2)
            record_now = Barrier(2)

            def reserve(proposal, ready=reserve_now):
                ready.wait(5)
                return self.store.reserve(proposal)

            def record(reservation, ready=record_now):
                ready.wait(5)
                return self.store.record_engine(reservation.attempt, _evidence())

            with ThreadPoolExecutor(2) as pool:
                decisions = tuple(pool.map(reserve, pair, timeout=15))
                self.assertEqual(sum(d.created for d in decisions), 1)
                self.assertEqual(decisions[0].attempt, decisions[1].attempt)
                self.assertEqual(sum(pool.map(record, decisions, timeout=15)), 1)
            self.assertEqual(self.rows(intent), ([(23, 5, 28, None)], []))

    def test_waiting_insert_observes_winner_in_new_read_committed_statement(self):
        original = _attempt()
        alternate = _attempt(original.intent)
        first_at_commit = Event()
        release_commit = Event()
        second_pid_known = Event()
        pids = {}

        class HeldCommit:
            def __init__(self):
                self.conn = _connect()
                pids["first"] = self.conn.get_backend_pid()

            def __getattr__(self, name):
                return getattr(self.conn, name)

            def commit(self):
                first_at_commit.set()
                if not release_commit.wait(4):
                    raise AssertionError("competing test connection did not release")
                return self.conn.commit()

        def competing_connection():
            conn = _connect()
            pids["second"] = conn.get_backend_pid()
            second_pid_known.set()
            return conn

        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(WorkspaceUsageJournal(HeldCommit).reserve, original)
            try:
                self.assertTrue(first_at_commit.wait(3))
                second = pool.submit(
                    WorkspaceUsageJournal(competing_connection).reserve, alternate
                )
                self.assertTrue(second_pid_known.wait(3))
                self.assertTrue(
                    _wait_for_lock(pids["second"], pids["first"]),
                    "a physical DB lock must be observed",
                )
            finally:
                release_commit.set()
            self.assertTrue(first.result(5).created)
            result = second.result(5)
        self.assertFalse(result.created)
        self.assertEqual(result.attempt, original)

    def test_rollback_before_committing_allows_one_fresh_claim(self):
        attempt = _attempt()

        class FailBeforeCommit:
            def __init__(self):
                self.conn = _connect()

            def __getattr__(self, name):
                return getattr(self.conn, name)

            def commit(self):
                raise RuntimeError("synthetic failure before commit")

        with self.assertRaisesRegex(RuntimeError, "before commit"):
            WorkspaceUsageJournal(FailBeforeCommit).reserve(attempt)
        now = _attempt(attempt.intent)
        self.assertTrue(self.store.reserve(now).created)
        self.assertEqual(self.store.reserve(attempt).attempt, now)

    def test_concurrent_conflicting_evidence_never_creates_two_counted_rows(self):
        attempt = _attempt()
        self.store.reserve(attempt)
        ready = Barrier(2)

        def record(evidence):
            ready.wait(5)
            try:
                return self.store.record_engine(attempt, evidence)
            except JournalConflict:
                return "conflict"

        different = replace(_evidence(), input_tokens=24, total_tokens=29)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(record, [_evidence(), different], timeout=15))
        self.assertCountEqual(results, [True, "conflict"])
        values, delivery = self.rows(attempt.intent)
        self.assertEqual(len(values), 1)
        self.assertIn(values[0], [(23, 5, 28, None), (24, 5, 29, None)])
        self.assertEqual(delivery, [])

    def test_writer_cannot_change_or_delete_old_rows(self):
        import psycopg2

        attempt = _attempt()
        self.store.reserve(attempt)
        self.store.record_engine(attempt, _evidence())
        for query in (
            "UPDATE workspace_usage_pilot.engine_terminal SET output_tokens=0",
            "DELETE FROM workspace_usage_pilot.attempt",
            "TRUNCATE workspace_usage_pilot.stream_outcome",
        ):
            conn = _connect()
            try:
                with (
                    conn.cursor() as cursor,
                    self.assertRaises(psycopg2.errors.InsufficientPrivilege),
                ):
                    cursor.execute(query)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
