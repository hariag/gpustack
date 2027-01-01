"""Read-only security audit for platform admins and organization owners."""

import json
from datetime import datetime
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, func, or_
from sqlmodel import select

from tokenflash.api.exceptions import InvalidException
from tokenflash.routes.audit_common import (
    EXPORT_LIMIT,
    AuditExportFormat,
    export_file,
    require_audit_reader,
    security_category,
    utc_time,
)
from tokenflash.schemas.common import Pagination
from tokenflash.schemas.management_audit import ManagementAuditLog as Log
from tokenflash.server.deps import SessionDep, TenantContextDep

router = APIRouter()

EventType = Literal["login", "permission", "access"]
Outcome = Literal["success", "denied", "error"]


class AuditFilters(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    category: Optional[EventType] = None
    result: Optional[Outcome] = None
    keyword: Optional[str] = Field(default=None, max_length=128)
    actor_ip: Optional[str] = Field(default=None, max_length=64)
    snapshot: Optional[int] = Field(default=None, ge=0, le=2**63 - 1)


class AuditQuery(AuditFilters):
    page: int = Field(default=1, ge=1, le=10_000_000)
    perPage: int = Field(default=20, ge=1, le=200)


class AuditExport(AuditFilters):
    format: AuditExportFormat = "csv"


class SecurityEvent(BaseModel):
    id: int
    created_at: datetime
    category: EventType
    action: str
    result: Outcome
    actor_id: Optional[int]
    actor_name: Optional[str]
    actor_ip: Optional[str]
    actor_kind: Optional[str]
    tenant_principal_id: Optional[int]
    tenant_name: Optional[str]
    resource_type: Optional[str]
    resource_id: Optional[str]
    resource_name: Optional[str]
    http_method: str
    request_path: str
    status_code: int
    request_id: Optional[str]
    before_redacted: Optional[dict]
    after_redacted: Optional[dict]


class AuditSummary(BaseModel):
    total: int
    success: int
    denied: int
    error: int


class AuditPage(BaseModel):
    items: list[SecurityEvent]
    pagination: Pagination
    summary: AuditSummary
    snapshot: int


def _predicates(scope: Optional[int], filters: AuditFilters):
    category = security_category()
    clauses = [
        category == filters.category if filters.category else category.is_not(None)
    ]
    if scope is not None:
        clauses.append(Log.tenant_principal_id == scope)
    if filters.snapshot is not None:
        clauses.append(Log.id <= filters.snapshot)
    if filters.start is not None:
        clauses.append(Log.created_at >= utc_time(filters.start))
    if filters.end is not None:
        # Half-open dates include the entire last day down to microseconds.
        clauses.append(Log.created_at < utc_time(filters.end))
    if (
        filters.start
        and filters.end
        and utc_time(filters.end) <= utc_time(filters.start)
    ):
        raise InvalidException(message="End must be later than start")
    if filters.actor_ip:
        clauses.append(Log.actor_ip == filters.actor_ip)
    if filters.keyword:
        cols = (
            Log.actor_name,
            Log.actor_ip,
            Log.resource_name,
            Log.tenant_name,
            Log.request_path,
            Log.request_id,
            Log.action,
            Log.resource_id,
        )
        matches = [col.icontains(filters.keyword, autoescape=True) for col in cols]
        if (
            filters.keyword.isascii()
            and filters.keyword.isdigit()
            and len(filters.keyword) <= 18
        ):
            value = int(filters.keyword)
            matches.extend((Log.actor_id == value, Log.id == value))
            if 100 <= value <= 599:
                matches.append(Log.status_code == value)
        clauses.append(or_(*matches))
    return clauses


def _rows(clauses, result: Optional[Outcome]):
    # Select only the fields intended for security readers. Historical
    # management payloads, secrets, key names and chain data are not exposed.
    fields = [
        getattr(Log, k)
        for k in SecurityEvent.model_fields
        if k not in ("category", "before_redacted", "after_redacted")
    ]
    stmt = select(
        *fields,
        security_category().label("category"),
        case((Log.category == "permission", Log.before_redacted)).label(
            "before_redacted"
        ),
        case((Log.category == "permission", Log.after_redacted)).label(
            "after_redacted"
        ),
    ).where(*clauses)
    if result:
        stmt = stmt.where(Log.result == result)
    return stmt.order_by(Log.id.desc())


def _event(row) -> SecurityEvent:
    return SecurityEvent.model_validate(row, from_attributes=True)


@router.get("", response_model=AuditPage)
async def list_access_audit(
    session: SessionDep,
    ctx: TenantContextDep,
    response: Response,
    query: Annotated[AuditQuery, Query()],
) -> AuditPage:
    """Outcome counters share all non-outcome filters. The selected counter
    is the list total. Pin pagination and export to the same append-only IDs.
    """
    scope = require_audit_reader(ctx)
    clauses = _predicates(scope, query)
    counts = select(
        func.max(Log.id),
        func.count(Log.id),
        func.count(case((Log.result == "success", 1))),
        func.count(case((Log.result == "denied", 1))),
        func.count(case((Log.result == "error", 1))),
    ).where(*clauses)
    latest, all_count, success, denied, error = (await session.exec(counts)).one()
    summary = AuditSummary(total=all_count, success=success, denied=denied, error=error)
    total = getattr(summary, query.result or "total")
    snapshot = latest or 0
    per = query.perPage
    stmt = (
        _rows([*clauses, Log.id <= snapshot], query.result)
        .offset((query.page - 1) * per)
        .limit(per)
    )
    rows = (await session.exec(stmt)).all() if total else []
    response.headers["Cache-Control"] = "no-store"
    return AuditPage(
        items=[_event(row) for row in rows],
        summary=summary,
        snapshot=snapshot,
        pagination=Pagination(
            page=query.page,
            perPage=per,
            total=total,
            totalPage=(total + per - 1) // per,
        ),
    )


@router.post("/export")
async def export_access_audit(
    body: AuditExport,
    session: SessionDep,
    ctx: TenantContextDep,
):
    scope = require_audit_reader(ctx)
    stmt = _rows(_predicates(scope, body), body.result).limit(EXPORT_LIMIT + 1)
    rows = (await session.exec(stmt)).all()
    data = []
    for row in rows:
        values = _event(row).model_dump()
        data.append(
            [
                (
                    json.dumps(value, ensure_ascii=False)
                    if isinstance(value, dict)
                    else value
                )
                for value in values.values()
            ]
        )
    return export_file(
        "access-audit", body.format, list(SecurityEvent.model_fields), data
    )
