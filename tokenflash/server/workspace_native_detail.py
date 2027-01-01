"""Single-writer native audit projection for an existing trusted journal.

Review only. This is not called by ordinary native or gateway middleware. An
enrolled product ingress must opt out of the competing stock detail writer
before invoking this exclusive path. Do not turn this on alongside that
writer, attach a public handler, or create billing/projected rollups here.
"""

from dataclasses import dataclass
from enum import Enum

from sqlalchemy import insert, select
from sqlalchemy.exc import SQLAlchemyError

from tokenflash.schemas.model_usage_details import ModelUsageDetails, USAGE_STATUS_OK
from tokenflash.schemas.principals import PrincipalType
from tokenflash.server.organization_quota import (
    QuotaOutcome,
    org_quota_dispatch_binding,
    org_quota_native_detail,
    reconcile_organization_quota,
)
from tokenflash.server.workspace_quota_dispatch import (
    _matches,
    opened_binding_predicate,
)
from tokenflash.server.workspace_quota_settlement import _admitted
from tokenflash.utils.rollup_tz import resolve_rollup_tz


class NativeDetailStatus(str, Enum):
    WRITTEN = "written"
    REPLAY = "replay"
    NOT_RESERVED = "not_reserved"
    CONFLICT = "conflict"
    STORAGE_UNCERTAIN = "storage_uncertain"


@dataclass(frozen=True)
class NativeDetailProjection:
    status: NativeDetailStatus
    detail_id: int | None = None


def _terminal_row_valid(row, bound) -> bool:
    return (
        row is not None
        and row.terminal_digest is not None
        and row.terminal_input_units == bound.input_tokens
        and row.terminal_output_units is not None
        and 0 < row.terminal_output_units <= bound.max_output_tokens
        and row.terminal_cached_input_units is not None
        and 0 <= row.terminal_cached_input_units <= row.terminal_input_units
        and bool(row.terminal_upstream_id)
        and row.terminal_recorded_at is not None
        and row.terminal_recorded_at.utcoffset() is not None
    )


async def _project_locked(session, attempt, bound, req):
    c = org_quota_dispatch_binding.c
    terminal = (
        await session.execute(
            select(
                c.terminal_digest,
                c.terminal_input_units,
                c.terminal_output_units,
                c.terminal_cached_input_units,
                c.terminal_upstream_id,
                c.terminal_recorded_at,
            )
            .where(*opened_binding_predicate(req, attempt, bound))
            .with_for_update()
        )
    ).one_or_none()
    if not _terminal_row_valid(terminal, bound):
        return NativeDetailProjection(NativeDetailStatus.CONFLICT)
    marker = org_quota_native_detail.c
    recorded = (
        await session.execute(
            select(
                marker.org_id,
                marker.dispatch_attempt_id,
                marker.terminal_digest,
                marker.detail_id,
            ).where(marker.operation_id == req.attempt_id)
        )
    ).one_or_none()
    proof = (req.org_id, attempt.attempt_id.hex, terminal.terminal_digest)
    if recorded is not None:
        if tuple(recorded)[:3] != proof:
            return NativeDetailProjection(NativeDetailStatus.CONFLICT)
        return NativeDetailProjection(NativeDetailStatus.REPLAY, recorded.detail_id)

    applied = await reconcile_organization_quota(
        session,
        req,
        verified_units=terminal.terminal_input_units + terminal.terminal_output_units,
    )
    if applied is not QuotaOutcome.RECONCILED:
        # Existing legacy settlement by itself is not proof that it is safe
        # to emit a new usage detail row. Do not adopt it or backfill on retry.
        return NativeDetailProjection(NativeDetailStatus.CONFLICT)
    target = attempt.target
    active = target.active_target
    decision = active.decision
    stamp = terminal.terminal_recorded_at
    detail = ModelUsageDetails.__table__
    detail_id = (
        await session.execute(
            insert(detail)
            .values(
                request_id=f"workspace-{req.attempt_id}",
                upstream_response_id=terminal.terminal_upstream_id,
                # Normal ingress path/method are not yet part of this durable
                # evidence. Do not substitute the Worker-side URI for them.
                user_id=decision.actor_id,
                model_id=active.model_id,
                model_name=attempt.expected_engine_model,
                model_route_id=decision.route.id,
                owner_principal_id=decision.route.owner_principal_id,
                consumer_principal_id=req.org_id,
                consumer_principal_kind=PrincipalType.ORG.value,
                cluster_id=target.cluster_id,
                api_key_id=decision.api_key_id,
                operation=decision.operation,
                date=stamp.astimezone(resolve_rollup_tz()).date(),
                prompt_token_count=terminal.terminal_input_units,
                completion_token_count=terminal.terminal_output_units,
                prompt_cached_token_count=terminal.terminal_cached_input_units,
                status_code=USAGE_STATUS_OK,
                completed=True,
                completed_at=stamp,
                created_at=stamp,
                updated_at=stamp,
            )
            .returning(detail.c.id)
        )
    ).scalar_one()
    await session.execute(
        insert(org_quota_native_detail).values(
            operation_id=req.attempt_id,
            org_id=proof[0],
            dispatch_attempt_id=proof[1],
            terminal_digest=proof[2],
            detail_id=detail_id,
        )
    )
    return NativeDetailProjection(NativeDetailStatus.WRITTEN, detail_id)


async def project_workspace_native_detail(
    *,
    attempt,
    bound,
    admission,
    open_session,
    enabled=False,
) -> NativeDetailProjection:
    """Commit one quota settlement and one normal detail row together.

    The operation marker is globally unique within this pilot. A competing
    snapshot, integrity failure, or ambiguous transaction returns no new
    authoritative result. The caller may retry without a worker reply.
    """
    if not _admitted(attempt, bound, admission, enabled):
        return NativeDetailProjection(NativeDetailStatus.NOT_RESERVED)
    req = admission.reservation
    if (
        not _matches(req, attempt, bound)
        or attempt.target.active_target.decision.api_key_id is not None
    ):
        return NativeDetailProjection(NativeDetailStatus.CONFLICT)
    try:
        async with open_session() as session:
            async with session.begin():
                return await _project_locked(session, attempt, bound, req)
    except (SQLAlchemyError, OSError):
        return NativeDetailProjection(NativeDetailStatus.STORAGE_UNCERTAIN)
