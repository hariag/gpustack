"""Unregistered adapter for the exact workspace chat dispatch boundary.

Never build an EnforcedChatTokenBound from HTTP input, byte/time limits, a
reported completion, or a guessed token count. Only a trusted transport
adapter that tokenizes the complete engine request and applies the exact
output cap to that same attempt can issue it. The current pinned transport
does not provide that contract and must leave this adapter disconnected.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from hashlib import sha256
from math import isfinite
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from tokenflash.api.workspace_terminal_receipt import PilotAttempt
from tokenflash.schemas.model_usage import OperationEnum
from tokenflash.server.workspace_quota_dispatch import bind_reserved_attempt
from tokenflash.server.organization_quota import (
    MAX_UNITS,
    QuotaKind,
    QuotaOutcome,
    QuotaRequest,
    reserve_organization_quota,
)


class WorkspaceQuotaStatus(str, Enum):
    ADMITTED = "admitted"
    DENIED = "denied"
    EXHAUSTED = "exhausted"
    UNAVAILABLE = "unavailable"
    REPLAY = "replay"


@dataclass(frozen=True)
class EnforcedChatTokenBound:
    """Internal transport attestation, not independently verified by this DTO.

    input_tokens includes the engine's actual chat template/special tokens.
    max_output_tokens must be imposed on the exact worker request, across
    choices. A missing/unsupported tokenizer, cap or transport must return None.
    """

    attempt: PilotAttempt
    prompt_digest: bytes
    input_tokens: int
    max_output_tokens: int
    worker_payload_digest: bytes | None = None


@dataclass(frozen=True)
class WorkspaceQuotaAdmission:
    status: WorkspaceQuotaStatus
    reservation: QuotaRequest | None = None


_EPOCH = date(1970, 1, 1)


def _matches_rendered_prompt(prompt: str, bound: EnforcedChatTokenBound) -> bool:
    try:
        return sha256(prompt.encode("utf-8")).digest() == bound.prompt_digest
    except UnicodeError:
        return False


async def admit_workspace_chat_quota(
    *,
    enabled: bool = False,
    attempt: PilotAttempt,
    prompt: str,
    bound: EnforcedChatTokenBound | None,
    open_session: Callable[[], AbstractAsyncContextManager[AsyncSession]],
    currently_authorized: Callable[[PilotAttempt], Awaitable[bool]],
    now: Callable[[], datetime],
    timeout_seconds: float = 1.0,
) -> WorkspaceQuotaAdmission:
    """Use a fresh transaction; never send response bytes or dispatch here.

    ADMITTED means the reservation was committed and reauthorization passed,
    not that a worker ran. The caller still rechecks authorization at its exact
    open-bound transport step. Uncertain commits and cancellation never return
    admission; a surviving reservation is replay-only on recovery. This
    private API is not intended to permit a flag-off fallback on an enabled route.
    """
    unavailable = WorkspaceQuotaAdmission(WorkspaceQuotaStatus.UNAVAILABLE)
    if (
        enabled is not True
        or type(attempt) is not PilotAttempt
        or type(attempt.operation_key) is not UUID
        or type(attempt.attempt_id) is not UUID
        or attempt.operation_key.int == 0
        or attempt.attempt_id.int == 0
        or type(prompt) is not str
        or type(bound) is not EnforcedChatTokenBound
        or bound.attempt is not attempt
        or type(bound.prompt_digest) is not bytes
        or (
            bound.worker_payload_digest is not None
            and (
                type(bound.worker_payload_digest) is not bytes
                or len(bound.worker_payload_digest) != 32
            )
        )
        or type(bound.input_tokens) is not int
        or type(bound.max_output_tokens) is not int
        or not 0 < bound.input_tokens <= MAX_UNITS
        or not 0 < bound.max_output_tokens <= MAX_UNITS - bound.input_tokens
        or type(timeout_seconds) not in (int, float)
        or not 0 < timeout_seconds <= 30
        or not isfinite(timeout_seconds)
    ):
        return unavailable
    if not _matches_rendered_prompt(prompt, bound):
        return unavailable

    decision = attempt.target.active_target.decision
    if (
        decision.operation is not OperationEnum.CHAT_COMPLETION
        or decision.consumer_principal_id == decision.actor_id
    ):
        return WorkspaceQuotaAdmission(WorkspaceQuotaStatus.DENIED)
    loop = asyncio.get_running_loop()
    stop_at = loop.time() + timeout_seconds

    def check_live() -> None:
        if asyncio.current_task().cancelling():
            raise asyncio.CancelledError
        if loop.time() >= stop_at:
            raise TimeoutError

    try:
        async with asyncio.timeout_at(stop_at):
            authorized = await currently_authorized(attempt)
            check_live()
            if authorized is not True:
                return WorkspaceQuotaAdmission(WorkspaceQuotaStatus.DENIED)
            stamp = now()
            if not isinstance(stamp, datetime) or stamp.utcoffset() is None:
                return unavailable
            request = QuotaRequest(
                org_id=decision.consumer_principal_id,
                kind=QuotaKind.TOKEN,
                period=(stamp.astimezone(timezone.utc).date() - _EPOCH).days,
                # Fresh retry attempt IDs must not authorize a new dispatch.
                attempt_id=attempt.operation_key.hex,
                units=bound.input_tokens + bound.max_output_tokens,
            )
            async with open_session() as session:
                async with session.begin():
                    check_live()
                    outcome = await reserve_organization_quota(session, request)
                    if outcome is QuotaOutcome.RESERVED:
                        await bind_reserved_attempt(session, request, attempt, bound)
                    check_live()
            check_live()
            if outcome is not QuotaOutcome.RESERVED:
                return WorkspaceQuotaAdmission(
                    {
                        QuotaOutcome.EXHAUSTED: WorkspaceQuotaStatus.EXHAUSTED,
                        QuotaOutcome.REPLAY: WorkspaceQuotaStatus.REPLAY,
                    }.get(outcome, WorkspaceQuotaStatus.UNAVAILABLE),
                )
            authorized = await currently_authorized(attempt)
            check_live()
            if authorized is not True:
                # Conservative: leave the admission reservation held. Only a
                # later trusted recovery can prove the operation never started.
                return WorkspaceQuotaAdmission(WorkspaceQuotaStatus.DENIED)
            return WorkspaceQuotaAdmission(WorkspaceQuotaStatus.ADMITTED, request)
    except (SQLAlchemyError, OSError, ValueError, OverflowError):
        return unavailable
