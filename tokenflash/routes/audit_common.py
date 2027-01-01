"""Scope, domain and safe file generation shared by the two audit views."""

import io
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi.responses import Response
from sqlalchemy import and_, case, or_

from tokenflash.api.access_audit import LOGIN_PATHS
from tokenflash.api.exceptions import ForbiddenException, InvalidException
from tokenflash.schemas.management_audit import ManagementAuditLog as Log
from tokenflash.schemas.principals import OrgRole, PrincipalType
from tokenflash.utils.tabular_export import _encode_csv_rows

EXPORT_LIMIT = 50_000
AuditExportFormat = Literal["csv", "xlsx"]


def require_audit_reader(ctx) -> Optional[int]:
    """Only an administrator in All mode may see platform-wide activity."""
    personal = getattr(ctx, "current_is_personal_scope", False)
    system = getattr(getattr(ctx, "user", None), "kind", None) == PrincipalType.SYSTEM
    scope = ctx.current_principal_id
    if not (personal or system or getattr(ctx, "scoped_cluster_id", None)):
        if ctx.is_platform_admin or (
            scope is not None and ctx.org_role == OrgRole.OWNER
        ):
            return scope
    raise ForbiddenException(
        message="Audit logs require a platform administrator or organization owner"
    )


def utc_time(value: datetime) -> datetime:
    """Naive legacy timestamps are UTC. Retain the instant of aware inputs."""
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def security_category():
    """Classify legacy entries without rewriting their sealed content."""
    legacy_iam = and_(
        Log.category.in_(("iam", "settings", "security")),
        or_(
            Log.resource_type.in_(
                ("users", "groups", "api-keys", "organizations", "ip-access-rules")
            ),
            Log.request_path == "/auth/update-password",
        ),
        ~Log.request_path.like("%/models%"),
        ~Log.request_path.like("%/model-%"),
        # The unauthenticated sign-in screen probes /users/me automatically.
        ~and_(
            Log.request_path == "/v2/users/me",
            Log.http_method == "GET",
            Log.status_code == 401,
        ),
    )
    return case(
        (Log.category.in_(("login", "permission", "access")), Log.category),
        (
            and_(Log.category == "auth", Log.request_path.in_(tuple(LOGIN_PATHS))),
            "login",
        ),
        (Log.request_path == "/auth/update-password", "permission"),
        (and_(legacy_iam, Log.http_method == "GET"), "access"),
        (legacy_iam, "permission"),
    )


def operations_only(stmt):
    # Heartbeats are frequent technical status updates, not operator changes.
    return stmt.where(
        security_category().is_(None), Log.request_path != "/v2/worker-status"
    )


def export_file(
    name: str, format: AuditExportFormat, headers: list[str], rows: list[list]
):
    if len(rows) > EXPORT_LIMIT:
        raise InvalidException(
            message="Too many audit rows. Narrow the filters before exporting."
        )
    if format == "xlsx":
        import xlsxwriter

        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {"in_memory": True})
        ws = wb.add_worksheet("audit_logs")
        ws.write_row(0, 0, headers)
        for idx, values in enumerate(rows, start=1):
            for col, val in enumerate(values):
                if isinstance(val, datetime):
                    val = val.isoformat()
                ws.write_string(idx, col, "" if val is None else str(val))
        wb.close()
        content = buf.getvalue()
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content = b"\xef\xbb\xbf" + _encode_csv_rows([headers, *rows])
        media_type = "text/csv; charset=utf-8"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name}.{format}"',
            "Cache-Control": "no-store",
        },
    )
