"""Lose the client response after a real commit; a different process verifies replay."""

import os
import sys
from dataclasses import replace
from uuid import UUID, uuid4

from test_workspace_usage_journal_pg import _connect, _evidence, _mac
from gpustack.server.workspace_usage_journal import (
    JournalConflict,
    StreamOutcome,
    UsageAttempt,
    UsageIntent,
    WorkspaceUsageJournal,
)

intent = UsageIntent(
    UUID("1348089c-f851-4b9c-a5fc-f2acbd65923a"),
    101,
    201,
    UUID("6411bb7d-ae87-4fe3-8c35-a68aa593244f"),
    301,
    202,
    _mac(b"same request after lost response"),
)

original = UsageAttempt(
    intent, UUID("6f44923b-49cd-4da3-97bf-492c40e25e2c"), (11, 22, 33, 44, 55)
)


class ExitAfterCommit:
    def __init__(self):
        self.base = _connect()

    def __getattr__(self, name):
        return getattr(self.base, name)

    def commit(self):
        self.base.commit()
        os._exit(77)


phase = sys.argv[1]
exit_store = WorkspaceUsageJournal(ExitAfterCommit)
verify_store = WorkspaceUsageJournal(_connect)
if phase == "lose-reserve":
    exit_store.reserve(original)
elif phase == "lose-engine":
    exit_store.record_engine(original, _evidence())
elif phase == "lose-outcome":
    exit_store.record_outcome(original, StreamOutcome.ASGI_SENT)
elif phase == "check-reserve":
    later = replace(original, attempt_id=uuid4(), placement=(1, 2, 3, 4, 5))
    receipt = verify_store.reserve(later)
    assert not receipt.created and receipt.attempt == original
    print(
        "CHECK commit-before-reply reservation replays original attempt after DB restart"
    )
elif phase == "check-engine":
    assert not verify_store.record_engine(original, _evidence())
    try:
        verify_store.record_engine(
            original, replace(_evidence(), cached_input_tokens=0)
        )
    except JournalConflict:
        pass
    else:
        raise AssertionError("changed terminal replay did not conflict")
    print("CHECK post-commit crash returns same worker evidence after DB restart")
elif phase == "check-outcome":
    assert not verify_store.record_outcome(original, StreamOutcome.ASGI_SENT)
    conn = _connect()
    try:
        args = original.intent.key
        match = " WHERE realm=%s AND actor=%s AND consumer=%s AND operation_key=%s"
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM workspace_usage_pilot.attempt" + match, args
            )
            assert cur.fetchone() == (1,)
            cur.execute(
                "SELECT COUNT(*), SUM(input_tokens), SUM(output_tokens), SUM(total_tokens) "
                "FROM workspace_usage_pilot.engine_terminal" + match,
                args,
            )
            assert cur.fetchone() == (1, 23, 5, 28)
            cur.execute(
                "SELECT outcome FROM workspace_usage_pilot.stream_outcome" + match, args
            )
            assert cur.fetchall() == [("asgi_sent",)]
    finally:
        conn.close()
    print(
        "CHECK exact one attempt, one 23+5=28 worker row, one separate server-send outcome"
    )
else:
    raise AssertionError("unknown phase")
