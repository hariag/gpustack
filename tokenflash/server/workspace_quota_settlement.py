"""Review-only terminal journal for a trusted transport adapter.

An opened permit is not network I/O, and this journal does not authenticate
transport. Never expose the recorder as an RPC or accept identities derived
from client data. The prototype persists no prompt, reply body or output text.
"""

from enum import Enum

from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError

from tokenflash.api.workspace_terminal_receipt import (
    ObservedWorkerReply,
    PilotAttempt,
    PilotTerminalStatus,
    validate_workspace_terminal,
)
from tokenflash.server.organization_quota import (
    QuotaOutcome,
    org_quota_dispatch_binding,
    reconcile_organization_quota,
)
from tokenflash.server.workspace_quota_admission import (
    EnforcedChatTokenBound,
    WorkspaceQuotaAdmission,
    WorkspaceQuotaStatus,
)
from tokenflash.server.workspace_quota_dispatch import (
    _matches,
    opened_binding_predicate,
)


class TerminalJournalOutcome(str, Enum):
    RECORDED = "recorded"
    REPLAY = "replay"
    NOT_RESERVED = "not_reserved"
    NO_OPEN_BINDING = "no_open_binding"
    CONFLICT = "conflict"
    STORAGE_UNCERTAIN = "storage_uncertain"


def _admitted(attempt, bound, admission, enabled):
    return (
        enabled is True
        and type(attempt) is PilotAttempt
        and type(bound) is EnforcedChatTokenBound
        and type(admission) is WorkspaceQuotaAdmission
        and admission.status is WorkspaceQuotaStatus.ADMITTED
        and admission.reservation is not None
    )


async def _load(session, predicates):
    c = org_quota_dispatch_binding.c
    row = await session.execute(
        select(
            c.terminal_digest, c.terminal_input_units, c.terminal_output_units
        ).where(*predicates)
    )
    return row.one_or_none()


async def journal_workspace_chat_terminal(
    *,
    attempt,
    bound,
    admission,
    reply,
    open_session,
    enabled=False,
):
    """Validate a completed reply and durably accept only the first exact proof.

    PostgreSQL READ COMMITTED: concurrent writes serialize on the binding row;
    after an update loses the race, its next statement sees the winner. Stricter
    isolation may return a retryable uncertainty instead. A replay requires the
    exact same body bytes and usage; equivalent reformatted JSON is a conflict.
    """
    if not _admitted(attempt, bound, admission, enabled):
        return TerminalJournalOutcome.NOT_RESERVED
    req = admission.reservation
    if type(reply) is not ObservedWorkerReply or not _matches(req, attempt, bound):
        return TerminalJournalOutcome.CONFLICT
    terminal = validate_workspace_terminal(attempt, reply, enabled=True)
    if (
        terminal.status is not PilotTerminalStatus.WORKER_COMPLETED
        or terminal.receipt is None
    ):
        return TerminalJournalOutcome.CONFLICT
    receipt = terminal.receipt
    usage = receipt.usage
    if (
        usage.input_tokens != bound.input_tokens
        or usage.output_tokens > bound.max_output_tokens
    ):
        return TerminalJournalOutcome.CONFLICT
    shape = (receipt.response_sha256, usage.input_tokens, usage.output_tokens)
    predicates = opened_binding_predicate(req, attempt, bound)
    c = org_quota_dispatch_binding.c
    try:
        async with open_session() as session:
            async with session.begin():
                result = await session.execute(
                    update(org_quota_dispatch_binding)
                    .where(*predicates, c.terminal_digest.is_(None))
                    .values(
                        terminal_digest=shape[0],
                        terminal_input_units=shape[1],
                        terminal_output_units=shape[2],
                        terminal_cached_input_units=usage.cached_input_tokens or 0,
                        terminal_upstream_id=receipt.upstream_completion_id,
                        terminal_recorded_at=func.now(),
                    )
                    .returning(c.operation_id)
                )
                if result.one_or_none() is not None:
                    return TerminalJournalOutcome.RECORDED
                existing = await _load(session, predicates)
                if existing is None:
                    return TerminalJournalOutcome.NO_OPEN_BINDING
                return (
                    TerminalJournalOutcome.REPLAY
                    if tuple(existing) == shape
                    else TerminalJournalOutcome.CONFLICT
                )
    except (SQLAlchemyError, OSError):
        return TerminalJournalOutcome.STORAGE_UNCERTAIN


async def settle_workspace_chat_quota(
    *,
    attempt,
    bound,
    admission,
    open_session,
    enabled=False,
):
    """Reconcile from the durable journal alone; no recreated reply is accepted.

    Revocation blocks new authorization, not settlement of previously incurred
    usage. An ambiguous dispatch without a receipt remains held, never refunded.
    """
    if not _admitted(attempt, bound, admission, enabled):
        return QuotaOutcome.NOT_RESERVED
    req = admission.reservation
    if not _matches(req, attempt, bound):
        return QuotaOutcome.CONFLICT
    predicates = opened_binding_predicate(req, attempt, bound)
    try:
        async with open_session() as session:
            async with session.begin():
                row = await _load(session, predicates)
                if (
                    row is None
                    or row.terminal_digest is None
                    or row.terminal_input_units != bound.input_tokens
                    or not 0 < row.terminal_output_units <= bound.max_output_tokens
                ):
                    return QuotaOutcome.CONFLICT
                return await reconcile_organization_quota(
                    session,
                    req,
                    verified_units=row.terminal_input_units + row.terminal_output_units,
                )
    except (SQLAlchemyError, OSError):
        return QuotaOutcome.CONFLICT
