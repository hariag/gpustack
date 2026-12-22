"""Default-off private resolution of a proven unstarted native chat operation."""

from enum import Enum

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from gpustack.server.organization_quota import (
    QuotaOutcome,
    org_quota_dispatch_binding,
    reconcile_organization_quota,
)
from gpustack.server.workspace_quota_admission import WorkspaceQuotaStatus
from gpustack.server.workspace_quota_dispatch import _digest, _key, _matches


class RecoveryState(str, Enum):
    NOT_CONFIGURED = "not_configured"
    NOT_PROVEN = "not_proven"
    RELEASED = "released_no_dispatch"
    ALREADY_RELEASED = "already_released"
    OPEN_UNCERTAIN = "opened_no_terminal"
    TERMINAL_CAN_SETTLE = "terminal_can_settle"
    STORAGE_UNCERTAIN = "storage_uncertain"


class _RollbackRelease(RuntimeError):
    pass


async def cancel_unopened_workspace_reservation(
    *, attempt, bound, admission, open_session, enabled: bool = False
) -> RecoveryState:
    """Release only if a durable same-row fence prevents even a racing dispatch.

    An opened request can have consumed tokens even if the final HTTP bytes
    were lost: report its state, never redispatch or synthesize zero usage.
    """
    if enabled is not True:
        return RecoveryState.NOT_CONFIGURED
    req = admission.reservation
    if (
        admission.status is not WorkspaceQuotaStatus.ADMITTED
        or req is None
        or not _matches(req, attempt, bound)
    ):
        return RecoveryState.NOT_PROVEN

    table = org_quota_dispatch_binding
    c = table.c
    try:
        async with open_session() as session:
            async with session.begin():
                row = (
                    await session.execute(
                        select(table)
                        .where(
                            *_key(req),
                            c.dispatch_attempt_id == attempt.attempt_id.hex,
                            c.binding_digest == _digest(req, attempt, bound),
                        )
                        .with_for_update()
                    )
                ).one_or_none()
                if row is None:
                    return RecoveryState.NOT_PROVEN
                if row.cancelled_before_open:
                    return RecoveryState.ALREADY_RELEASED
                if row.opened:
                    if row.terminal_digest is not None:
                        return RecoveryState.TERMINAL_CAN_SETTLE
                    return RecoveryState.OPEN_UNCERTAIN
                await session.execute(
                    update(table).where(*_key(req)).values(cancelled_before_open=True)
                )
                if (
                    await reconcile_organization_quota(session, req, verified_units=0)
                    is not QuotaOutcome.RECONCILED
                ):
                    raise _RollbackRelease
        return RecoveryState.RELEASED
    except _RollbackRelease:
        return RecoveryState.NOT_PROVEN
    except (SQLAlchemyError, OSError, AttributeError, TypeError, ValueError):
        return RecoveryState.STORAGE_UNCERTAIN
