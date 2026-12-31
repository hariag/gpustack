"""Read-only management audit log query, export, and integrity verification API."""

import io
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import select

from gpustack.api.exceptions import ForbiddenException
from gpustack.api.management_audit import verify_audit_chain
from gpustack.schemas.common import Pagination
from gpustack.schemas.management_audit import (
    ManagementAuditLog,
    ManagementAuditLogPublic,
    ManagementAuditLogsPublic,
    ManagementAuditMeta,
    ManagementAuditVerifyResult,
)
from gpustack.schemas.principals import OrgRole
from gpustack.server.deps import PlatformAdminDep, SessionDep, TenantContextDep
from gpustack.utils.tabular_export import _encode_csv_rows

router = APIRouter()

AuditExportFormat = Literal["csv", "xlsx"]


class ManagementAuditExportRequest(BaseModel):
    format: AuditExportFormat = "csv"
    start: Optional[datetime] = None
    end: Optional[datetime] = None
    category: Optional[str] = None
    action: Optional[str] = None
    result: Optional[str] = None
    actor_ip: Optional[str] = None


def _require_audit_reader(ctx) -> Optional[int]:
    """Return tenant filter (None for platform admin, org_id for org owner)."""
    if ctx.is_platform_admin:
        return None
    if ctx.org_role == OrgRole.OWNER and ctx.current_principal_id is not None:
        return ctx.current_principal_id
    raise ForbiddenException(
        message="Management audit logs require platform admin or organization owner"
    )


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
):
    if tenant_scope is not None:
        stmt = stmt.where(ManagementAuditLog.tenant_principal_id == tenant_scope)
    elif tenant_principal_id is not None:
        stmt = stmt.where(ManagementAuditLog.tenant_principal_id == tenant_principal_id)
    if start is not None:
        stmt = stmt.where(ManagementAuditLog.created_at >= start.replace(tzinfo=None))
    if end is not None:
        stmt = stmt.where(ManagementAuditLog.created_at <= end.replace(tzinfo=None))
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
    actor_id: Optional[int] = None,
    actor_ip: Optional[str] = None,
    tenant_principal_id: Optional[int] = None,
    resource_type: Optional[str] = None,
    result: Optional[str] = None,
    status_code: Optional[int] = None,
    request_id: Optional[str] = None,
) -> ManagementAuditLogsPublic:
    """List management audit events visible to the caller."""
    tenant_scope = _require_audit_reader(ctx)
    filter_kwargs = dict(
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
        select(func.count(ManagementAuditLog.id)), tenant_scope, **filter_kwargs
    )
    total = int((await session.exec(count_stmt)).one() or 0)
    data_stmt = (
        _apply_filters(select(ManagementAuditLog), tenant_scope, **filter_kwargs)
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
    session: SessionDep, ctx: TenantContextDep
) -> ManagementAuditMeta:
    """Return available audit filter categories and actions."""
    tenant_scope = _require_audit_reader(ctx)
    cat_stmt = select(ManagementAuditLog.category).distinct()
    act_stmt = select(ManagementAuditLog.action).distinct()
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
        )
        .order_by(ManagementAuditLog.id.desc())
        .limit(50000)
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
    if body.format == "xlsx":
        import xlsxwriter

        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True, "constant_memory": True})
        ws = wb.add_worksheet("audit_logs")
        ws.write_row(0, 0, headers)
        for idx, row_vals in enumerate(data_rows, start=1):
            ws.write_row(
                idx,
                0,
                [
                    (
                        ""
                        if v is None
                        else (v.isoformat() if isinstance(v, datetime) else v)
                    )
                    for v in row_vals
                ],
            )
        wb.close()
        buf.seek(0)
        return Response(
            content=buf.getvalue(),
            media_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
            headers={
                "Content-Disposition": 'attachment; filename="management-audit-logs.xlsx"'
            },
        )
    csv_bytes = b"\xef\xbb\xbf" + _encode_csv_rows([headers, *data_rows])
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="management-audit-logs.csv"'
        },
    )


@router.get("/verify", response_model=ManagementAuditVerifyResult)
async def verify_management_audit_integrity(
    session: SessionDep,
    ctx: PlatformAdminDep,
    start_id: Optional[int] = None,
    end_id: Optional[int] = None,
) -> ManagementAuditVerifyResult:
    """Verify SHA-256 hash-chain integrity across sealed management audit logs."""
    result = await verify_audit_chain(session, start_id=start_id, end_id=end_id)
    return ManagementAuditVerifyResult(**result)
