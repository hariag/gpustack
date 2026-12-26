"""Unregistered prototype: persist stable-operation and exact dispatch provenance."""

from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID
from enum import Enum
import json

from sqlalchemy import insert, update
from sqlalchemy.exc import SQLAlchemyError

from gpustack.server.organization_quota import QuotaKind, org_quota_dispatch_binding


def _json(value):
    if isinstance(value, UUID):
        return value.hex
    if isinstance(value, datetime) and value.utcoffset() is not None:
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, Enum):
        return value.value
    raise TypeError("Unsupported trusted binding value")


def _digest(req, attempt, bound):
    data = {
        "attempt": asdict(attempt),
        "period": req.period,
        "prompt_digest": bound.prompt_digest.hex(),
        "worker_payload_digest": (
            None
            if bound.worker_payload_digest is None
            else bound.worker_payload_digest.hex()
        ),
        "input_tokens": bound.input_tokens,
        "max_output_tokens": bound.max_output_tokens,
    }
    return sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), default=_json).encode()
    ).hexdigest()


def _key(req):
    c = org_quota_dispatch_binding.c
    return (
        c.org_id == req.org_id,
        c.kind == req.kind.value,
        c.operation_id == req.attempt_id,
    )


def _matches(req, attempt, bound):
    return (
        req.kind is QuotaKind.TOKEN
        and req.org_id == attempt.target.active_target.decision.consumer_principal_id
        and req.attempt_id == attempt.operation_key.hex
        and req.units == bound.input_tokens + bound.max_output_tokens
        and bound.attempt is attempt
    )


async def bind_reserved_attempt(session, req, attempt, bound):
    """Caller must own the same transaction that inserted the reservation."""
    if not _matches(req, attempt, bound):
        raise ValueError("Quota binding mismatch")
    await session.execute(
        insert(org_quota_dispatch_binding).values(
            org_id=req.org_id,
            kind=req.kind.value,
            operation_id=req.attempt_id,
            dispatch_attempt_id=attempt.attempt_id.hex,
            binding_digest=_digest(req, attempt, bound),
            opened=False,
        )
    )


async def open_bound_dispatch(
    *, attempt, bound, admission, open_session, currently_authorized, enabled=False
):
    """One committed opening grants one caller permission to dispatch.

    An ambiguous commit is fail-closed. This does not itself open worker I/O.
    A trusted caller must still bind the exact HTTP transport and recheck auth.
    """
    from gpustack.api.workspace_terminal_receipt import PilotAttempt
    from gpustack.server.workspace_quota_admission import (
        EnforcedChatTokenBound,
        WorkspaceQuotaAdmission,
        WorkspaceQuotaStatus,
    )

    if (
        enabled is not True
        or type(attempt) is not PilotAttempt
        or type(bound) is not EnforcedChatTokenBound
        or type(admission) is not WorkspaceQuotaAdmission
        or admission.status is not WorkspaceQuotaStatus.ADMITTED
        or admission.reservation is None
    ):
        return False
    req = admission.reservation
    try:
        if (
            not _matches(req, attempt, bound)
            or await currently_authorized(attempt) is not True
        ):
            return False
        c = org_quota_dispatch_binding.c
        async with open_session() as session:
            async with session.begin():
                row = (
                    await session.execute(
                        update(org_quota_dispatch_binding)
                        .where(
                            *_key(req),
                            c.opened.is_(False),
                            c.cancelled_before_open.is_(False),
                            c.dispatch_attempt_id == attempt.attempt_id.hex,
                            c.binding_digest == _digest(req, attempt, bound),
                        )
                        .values(opened=True)
                        .returning(c.operation_id)
                    )
                ).one_or_none()
        return row is not None
    except (SQLAlchemyError, OSError, ValueError, TypeError, AttributeError):
        return False


def opened_binding_predicate(req, attempt, bound):
    c = org_quota_dispatch_binding.c
    return (
        *_key(req),
        c.opened.is_(True),
        c.dispatch_attempt_id == attempt.attempt_id.hex,
        c.binding_digest == _digest(req, attempt, bound),
    )
