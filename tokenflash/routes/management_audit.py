"""Read-only management audit log query, export, and integrity verification API."""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import select

from tokenflash.api.exceptions import ForbiddenException
from tokenflash.api.management_audit import verify_audit_chain
from tokenflash.routes.audit_common import (
    EXPORT_LIMIT,
    AuditExportFormat,
    export_file,
    operations_only,
    require_audit_reader as _require_audit_reader,
    utc_time,
)
from tokenflash.schemas.common import DatabaseId, Pagination
from tokenflash.schemas.management_audit import (
    ManagementAuditLog,
    ManagementAuditLogPublic,
    ManagementAuditLogsPublic,
    ManagementAuditMeta,
    ManagementAuditVerifyResult,
)
from tokenflash.server.deps import PlatformAdminDep, SessionDep, TenantContextDep

router = APIRouter()


class ManagementAuditExportRequest(BaseModel):
    format: AuditExportFormat = "csv"
    operations: bool = False
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    category: Optional[str] = None
    action: Optional[str] = None
    result: Optional[str] = None
    actor_ip: Optional[str] = None


def _apply_filters(
    stmt,
    tenant_scope: Optional[int],
    *,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    category: Optional[str] = None,
    action: Optional[str] = None,
    actor_id: Optional[int] = None,
    actor_ip: Optional[str] = None,
    tenant_principal_id: Optional[int] = None,
    resource_type: Optional[str] = None,
    result: Optional[str] = None,
    status_code: Optional[int] = None,
    request_id: Optional[str] = None,
    operations: bool = False,
):
    if operations:
        stmt = operations_only(stmt)
    if tenant_scope is not None:
        stmt = stmt.where(ManagementAuditLog.tenant_principal_id == tenant_scope)
    elif tenant_principal_id is not None:
        stmt = stmt.where(ManagementAuditLog.tenant_principal_id == tenant_principal_id)
    if start is not None:
        stmt = stmt.where(ManagementAuditLog.created_at >= utc_time(start))
    if end is not None:
        stmt = stmt.where(ManagementAuditLog.created_at <= utc_time(end))
    if category:
        stmt = stmt.where(ManagementAuditLog.category == category)
    if action:
        stmt = stmt.where(ManagementAuditLog.action == action)
    if actor_id is not None:
        stmt = stmt.where(ManagementAuditLog.actor_id == actor_id)
    if actor_ip:
        stmt = stmt.where(ManagementAuditLog.actor_ip == actor_ip)
    if resource_type:
        stmt = stmt.where(ManagementAuditLog.resource_type == resource_type)
    if result:
        stmt = stmt.where(ManagementAuditLog.result == result)
    if status_code is not None:
        stmt = stmt.where(ManagementAuditLog.status_code == status_code)
    if request_id:
        stmt = stmt.where(ManagementAuditLog.request_id == request_id)
    return stmt


_PAGE_QUERY = Query(default=1, ge=1)
_PER_PAGE_QUERY = Query(default=50, ge=1, le=200)


@router.get("", response_model=ManagementAuditLogsPublic)
async def list_management_audit_logs(
    session: SessionDep,
    ctx: TenantContextDep,
    page: int = _PAGE_QUERY,
    perPage: int = _PER_PAGE_QUERY,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    category: Optional[str] = None,
    action: Optional[str] = None,
    actor_id: Optional[DatabaseId] = None,
    actor_ip: Optional[str] = None,
    tenant_principal_id: Optional[DatabaseId] = None,
    resource_type: Optional[str] = None,
    result: Optional[str] = None,
    status_code: Optional[int] = None,
    request_id: Optional[str] = None,
    operations: bool = False,
) -> ManagementAuditLogsPublic:
    """List management audit events visible to the caller."""
    tenant_scope = _require_audit_reader(ctx)
    filter_kwargs = dict(
        operations=operations,
        start=start,
        end=end,
        category=category,
        action=action,
        actor_id=actor_id,
        actor_ip=actor_ip,
        tenant_principal_id=tenant_principal_id,
        resource_type=resource_type,
        result=result,
        status_code=status_code,
        request_id=request_id,
    )
    count_stmt = _apply_filters(
        select(func.count(ManagementAuditLog.id), func.max(ManagementAuditLog.id)),
        tenant_scope,
        **filter_kwargs,
    )
    total, latest = (await session.exec(count_stmt)).one()
    data_stmt = (
        _apply_filters(select(ManagementAuditLog), tenant_scope, **filter_kwargs)
        .where(ManagementAuditLog.id <= (latest or 0))
        .order_by(ManagementAuditLog.id.desc())
        .offset((page - 1) * perPage)
        .limit(perPage)
    )
    rows = (await session.exec(data_stmt)).all()
    total_page = (total + perPage - 1) // perPage if total else 0
    return ManagementAuditLogsPublic(
        items=[
            ManagementAuditLogPublic.model_validate(row, from_attributes=True)
            for row in rows
        ],
        pagination=Pagination(
            page=page, perPage=perPage, total=total, totalPage=total_page
        ),
    )


@router.get("/meta", response_model=ManagementAuditMeta)
async def get_management_audit_meta(
    session: SessionDep, ctx: TenantContextDep, operations: bool = False
) -> ManagementAuditMeta:
    """Return available audit filter categories and actions."""
    tenant_scope = _require_audit_reader(ctx)
    cat_stmt = select(ManagementAuditLog.category).distinct()
    act_stmt = select(ManagementAuditLog.action).distinct()
    if operations:
        cat_stmt = operations_only(cat_stmt)
        act_stmt = operations_only(act_stmt)
    if tenant_scope is not None:
        cat_stmt = cat_stmt.where(
            ManagementAuditLog.tenant_principal_id == tenant_scope
        )
        act_stmt = act_stmt.where(
            ManagementAuditLog.tenant_principal_id == tenant_scope
        )
    categories = sorted(c for c in (await session.exec(cat_stmt)).all() if c)
    actions = sorted(a for a in (await session.exec(act_stmt)).all() if a)
    return ManagementAuditMeta(categories=categories, actions=actions)


@router.post("/export/estimate")
async def estimate_management_audit_export(
    body: ManagementAuditExportRequest,
    session: SessionDep,
    ctx: TenantContextDep,
):
    """Estimate row count for a management audit export."""
    tenant_scope = _require_audit_reader(ctx)
    count_stmt = _apply_filters(
        select(func.count(ManagementAuditLog.id)),
        tenant_scope,
        start=body.start,
        end=body.end,
        category=body.category,
        action=body.action,
        result=body.result,
        actor_ip=body.actor_ip,
        operations=body.operations,
    )
    total = int((await session.exec(count_stmt)).one() or 0)
    return {"estimated_rows": total, "format": body.format}


@router.post("/export")
async def export_management_audit_logs(
    body: ManagementAuditExportRequest,
    session: SessionDep,
    ctx: TenantContextDep,
):
    """Export filtered management audit logs as CSV or XLSX."""
    tenant_scope = _require_audit_reader(ctx)
    stmt = (
        _apply_filters(
            select(ManagementAuditLog),
            tenant_scope,
            start=body.start,
            end=body.end,
            category=body.category,
            action=body.action,
            result=body.result,
            actor_ip=body.actor_ip,
            operations=body.operations,
        )
        .order_by(ManagementAuditLog.id.desc())
        .limit(EXPORT_LIMIT + 1)
    )
    rows = (await session.exec(stmt)).all()
    headers = [
        "id",
        "created_at",
        "action",
        "category",
        "actor_id",
        "actor_name",
        "actor_ip",
        "tenant_principal_id",
        "resource_type",
        "resource_id",
        "http_method",
        "request_path",
        "status_code",
        "result",
        "entry_hash",
    ]
    data_rows = [[getattr(row, col) for col in headers] for row in rows]
    return export_file("management-audit-logs", body.format, headers, data_rows)


@router.get("/verify", response_model=ManagementAuditVerifyResult)
async def verify_management_audit_integrity(
    session: SessionDep,
    ctx: PlatformAdminDep,
    start_id: Optional[DatabaseId] = None,
    end_id: Optional[DatabaseId] = None,
) -> ManagementAuditVerifyResult:
    """Verify SHA-256 hash-chain integrity across sealed management audit logs."""
    if _require_audit_reader(ctx) is not None:
        raise ForbiddenException(message="Chain verification requires platform scope")
    result = await verify_audit_chain(session, start_id=start_id, end_id=end_id)
    return ManagementAuditVerifyResult(**result)
