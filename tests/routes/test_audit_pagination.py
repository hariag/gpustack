"""Exercise filters, classification and append-only pagination on in-memory rows."""

import csv
import io
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import Response
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.routes.access_audit import (
    AuditExport,
    AuditQuery,
    export_access_audit,
    list_access_audit,
)
from tokenflash.routes.management_audit import list_management_audit_logs
from tokenflash.schemas.management_audit import ManagementAuditLog as Log
from tokenflash.schemas.principals import OrgRole, PrincipalType


def _log(
    category,
    path,
    owner=None,
    result="success",
    method="POST",
    when="2027-01-02T00:00:00+08:00",
):
    return Log(
        category=category,
        action="test",
        created_at=datetime.fromisoformat(when).astimezone(timezone.utc),
        request_path=path,
        http_method=method,
        status_code={"denied": 403, "success": 200, "error": 500}[result],
        resource_type=path.split("/")[2],
        actor_name="Tester",
        actor_id=13,
        tenant_principal_id=owner,
        result=result,
        after_redacted={"role": "member"},
    )


@pytest.mark.asyncio
async def test_security_and_operations_are_disjoint_and_pagination_survives_new_rows():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    ctx = SimpleNamespace(
        user=SimpleNamespace(kind=PrincipalType.USER),
        is_platform_admin=True,
        current_principal_id=None,
        org_role=OrgRole.OWNER,
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(lambda c: Log.__table__.create(c))
        async with AsyncSession(engine, expire_on_commit=False) as session:
            session.add_all(
                [
                    _log("auth", "/auth/login"),
                    _log("login", "/auth/logout"),
                    _log("iam", "/v2/users/4", result="denied"),
                    _log("access", "/v2/organizations/9/members", 9, method="GET"),
                    _log("permission", "/v2/organizations/9/members/13", 9),
                    _log(
                        "permission",
                        "/v2/organizations/8/members/13",
                        8,
                        result="error",
                    ),
                    _log("model", "/v2/models/1", 9),
                    _log("route", "/v2/model-routes", 9),
                    _log("governance", "/v2/worker-status"),
                    _log(
                        "permission", "/v2/groups/3", when="2027-01-03T00:00:00+08:00"
                    ),
                    _log(
                        "permission",
                        "/v2/users/2",
                        when="2027-01-02T23:59:59.999999+08:00",
                    ),
                ]
            )
            await session.commit()
            start = datetime.fromisoformat("2027-01-02T00:00:00+08:00")
            end = datetime.fromisoformat("2027-01-03T00:00:00+08:00")

            async def query(**params):
                return await list_access_audit(
                    session, ctx, Response(), AuditQuery(start=start, end=end, **params)
                )

            first = await query(perPage=3)
            assert first.summary.model_dump() == dict(
                total=7, success=5, denied=1, error=1
            )
            assert first.pagination.totalPage == 3
            assert [r.id for r in first.items] == [11, 6, 5]
            assert first.items[-1].after_redacted == {"role": "member"}
            session.add(_log("login", "/auth/login"))
            await session.commit()
            second = await query(page=2, perPage=3, snapshot=first.snapshot)
            assert second.summary == first.summary
            assert [r.id for r in second.items] == [4, 3, 2]
            assert all(r.after_redacted is None for r in second.items)
            assert (await query(keyword="tESTer")).pagination.total == 8
            assert (await query(category="login")).pagination.total == 3
            assert (await query(result="denied")).pagination.total == 1
            export = await export_access_audit(
                AuditExport(start=start, end=end, snapshot=first.snapshot), session, ctx
            )
            rows = list(csv.DictReader(io.StringIO(export.body.decode("utf-8-sig"))))
            assert [int(row["id"]) for row in rows] == [11, 6, 5, 4, 3, 2, 1]
            ctx.current_principal_id = 9
            for admin in (True, False):
                ctx.is_platform_admin = admin
                scoped = await query()
                assert [e.id for e in scoped.items] == [5, 4]
                assert (await query(category="login")).summary.total == 0
                ops = await list_management_audit_logs(
                    session, ctx, page=1, perPage=10, operations=True
                )
                assert [e.id for e in ops.items] == [8, 7]
                filtered = await export_access_audit(
                    AuditExport(category="permission"), session, ctx
                )
                exported = list(
                    csv.DictReader(io.StringIO(filtered.body.decode("utf-8-sig")))
                )
                assert [int(row["id"]) for row in exported] == [5]
    finally:
        await engine.dispose()
