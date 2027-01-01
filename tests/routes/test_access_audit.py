"""Security-audit routes against a mocked session, including organization scoping."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from tokenflash.api.auth import get_current_user
from tokenflash.api.tenant import get_tenant_context
from tokenflash.routes.audit_common import utc_time
from tokenflash.schemas.management_audit import ManagementAuditLog
from tokenflash.schemas.principals import OrgRole, PrincipalType
from tokenflash.server.deps import get_session


def _ctx(scope=None, admin=True, role=None, kind=PrincipalType.USER):
    return SimpleNamespace(
        user=SimpleNamespace(id=9, kind=kind, is_admin=admin),
        current_principal_id=scope,
        current_is_personal_scope=scope == 9,
        is_platform_admin=admin,
        org_role=role,
    )


@pytest.fixture
def client_ctx(monkeypatch, management_app):
    session = SimpleNamespace(exec=AsyncMock())
    ctx = _ctx()
    monkeypatch.setattr(
        management_app,
        "dependency_overrides",
        {
            get_current_user: lambda: ctx.user,
            get_tenant_context: lambda: ctx,
            get_session: lambda: session,
        },
    )
    with TestClient(management_app) as client:
        yield client, ctx, session


def _event():
    return ManagementAuditLog(
        id=8,
        created_at=datetime(2026, 12, 31, 16, tzinfo=timezone.utc),
        category="permission",
        action="membership.update",
        actor_id=3,
        actor_name="=123",
        tenant_principal_id=11,
        http_method="PUT",
        request_path="/v2/organizations/11/members/7",
        resource_id="7",
        resource_name="alice",
        status_code=200,
        result="success",
        before_redacted={"role": "member"},
        after_redacted={"role": "owner"},
        api_key_name="private",
        user_agent="private",
    )


@pytest.mark.parametrize(
    "principal",
    [
        _ctx(11, False, OrgRole.MEMBER),
        _ctx(9, True),
        _ctx(None, False),
        _ctx(None, True, kind=PrincipalType.SYSTEM),
    ],
)
def test_no_audit_surface_for_regular_members_personal_scope_or_workers(
    client_ctx, principal
):
    client, ctx, session = client_ctx
    ctx.__dict__.update(vars(principal))
    for path in ("access", "management"):
        assert client.get("/v2/audit/" + path).status_code == 403
        assert client.post(f"/v2/audit/{path}/export", json={}).status_code == 403
    assert client.get("/v2/audit/management/meta").status_code == 403
    assert (
        client.post("/v2/audit/management/export/estimate", json={}).status_code == 403
    )
    session.exec.assert_not_awaited()


def _sql(call):
    return str(call.args[0].compile(compile_kwargs={"literal_binds": True}))


@pytest.mark.parametrize("admin", [True, False])
def test_scoped_counts_pagination_and_export_share_filter(client_ctx, admin):
    client, ctx, session = client_ctx
    ctx.__dict__.update(vars(_ctx(11, admin, OrgRole.OWNER)))
    counts = MagicMock()
    counts.one.return_value = (18, 4, 2, 1, 1)
    results = MagicMock()
    results.all.return_value = [_event()]
    session.exec.side_effect = [counts, results, results]
    filters = {
        "category": "permission",
        "result": "success",
        "start": "2027-01-01T00:00:00+08:00",
        "end": "2027-01-02T00:00:00+08:00",
        "actor_ip": "10.0.0.1",
        "snapshot": 18,
        "keyword": "al%_",
        "tenant_principal_id": 999,
    }
    response = client.get(
        "/v2/audit/access", params={**filters, "page": 2, "perPage": 1}
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["summary"] == {"total": 4, "success": 2, "denied": 1, "error": 1}
    assert data["pagination"] == {"page": 2, "perPage": 1, "total": 2, "totalPage": 2}
    assert data["snapshot"] == 18
    assert data["items"][0]["after_redacted"] == {"role": "owner"}
    assert "private" not in response.text
    export = client.post("/v2/audit/access/export", json=filters)
    assert export.status_code == 200, export.text
    assert "membership.update" in export.text and "private" not in export.text
    assert ",=123," not in export.text
    sql = [_sql(call) for call in session.exec.await_args_list]
    for statement in sql:
        assert "tenant_principal_id = 11" in statement
        assert "tenant_principal_id = 999" not in statement
        assert "id <= 18" in statement and "10.0.0.1" in statement
        assert "2026-12-31 16:00:00" in statement
        assert "created_at < '2027-01-01 16:00:00" in statement
        assert "al/%/_" in statement
    assert "LIMIT 1 OFFSET 1" in sql[1]
    assert "OFFSET 1" not in sql[2]


def test_empty_result_does_not_refetch_an_unbounded_page(client_ctx):
    client, ctx, session = client_ctx
    session.exec.return_value = MagicMock()
    session.exec.return_value.one.return_value = (None, 0, 0, 0, 0)
    resp = client.get("/v2/audit/access")
    assert resp.status_code == 200
    assert resp.json()["snapshot"] == 0 and resp.json()["items"] == []
    assert resp.json()["pagination"]["totalPage"] == 0
    session.exec.assert_awaited_once()


@pytest.mark.parametrize(
    "params",
    [
        {"page": 0},
        {"perPage": 201},
        {"snapshot": -1},
        {"category": "model"},
        {"result": "unknown"},
        {"start": "2027-01-01", "end": "2026-12-30"},
    ],
)
def test_reject_invalid_queries_before_touching_storage(client_ctx, params):
    client, _, session = client_ctx
    assert client.get("/v2/audit/access", params=params).status_code in (400, 422)
    session.exec.assert_not_awaited()


def test_aware_dates_are_converted_instead_of_dropping_timezone():
    assert utc_time(datetime.fromisoformat("2027-01-01T00:00:00+08:00")) == datetime(
        2026, 12, 31, 16
    )
