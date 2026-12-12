"""Narrow workspace deployment route: authorization, SQL, and wire projection."""

import json
from types import SimpleNamespace

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.auth import get_current_user
from gpustack.api.exceptions import ForbiddenException, register_handlers
from gpustack.api.tenant import TenantContext, get_tenant_context
from gpustack.routes.routes import management_router
from gpustack.schemas.principals import OrgRole, PrincipalType
from gpustack.server.db import get_session

_PATH = "/v2/models/workspace-summary"
_SECRET_MARKER = "workspace-private-config-sentinel"
_ENV_VALUE = json.dumps({"MUST_NOT_LEAK": _SECRET_MARKER})
_FIELDS = {
    "id",
    "name",
    "owner_principal_id",
    "backend",
    "desired_replicas",
    "ready_replicas",
}


def _context(
    scope=10,
    *,
    role=OrgRole.OWNER,
    admin=False,
    personal=False,
    kind=PrincipalType.USER,
):
    user = SimpleNamespace(id=7, name="fixture-owner", kind=kind, is_admin=admin)
    return TenantContext(
        user=user,
        is_platform_admin=admin,
        current_principal_id=scope,
        org_role=role,
        current_is_personal_scope=personal,
    )


@pytest.fixture(scope="module")
def summary_app():
    app = FastAPI()
    register_handlers(app)
    app.include_router(management_router)
    return app


@pytest_asyncio.fixture
async def summary_api(summary_app):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        # Deliberately include secret-bearing columns in real SQL fixtures;
        # the new projection must never select them at all.
        await conn.exec_driver_sql("""
            CREATE TABLE models (
                id INTEGER PRIMARY KEY, name TEXT, owner_principal_id INTEGER,
                backend TEXT, replicas INTEGER, ready_replicas INTEGER,
                roles JSON, disaggregation JSON, pd_revision_state JSON,
                deleted_at TEXT, env JSON, run_command TEXT
            )
            """)
        await conn.exec_driver_sql(
            "INSERT INTO models VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    1,
                    "A model",
                    10,
                    "vllm",
                    3,
                    2,
                    None,
                    None,
                    None,
                    None,
                    _ENV_VALUE,
                    _SECRET_MARKER,
                ),
                (
                    2,
                    "B model",
                    20,
                    "dYNaMo",
                    5,
                    3,
                    None,
                    None,
                    None,
                    None,
                    _ENV_VALUE,
                    _SECRET_MARKER,
                ),
                (
                    3,
                    "A role deployment",
                    10,
                    _SECRET_MARKER,
                    2,
                    5,
                    "[{}]",
                    '{"prefill":{}}',
                    None,
                    None,
                    _ENV_VALUE,
                    _SECRET_MARKER,
                ),
                (
                    4,
                    "A deleted",
                    10,
                    "Custom",
                    1,
                    1,
                    None,
                    None,
                    None,
                    "2026-12-12",
                    _ENV_VALUE,
                    _SECRET_MARKER,
                ),
                (
                    5,
                    "A legacy JSON null",
                    10,
                    None,
                    1,
                    0,
                    "[]",
                    "null",
                    "null",
                    None,
                    _ENV_VALUE,
                    _SECRET_MARKER,
                ),
            ],
        )
    sql = []
    event.listen(
        engine.sync_engine,
        "before_cursor_execute",
        lambda _conn, _cursor, statement, _params, _context, _executemany: sql.append(
            statement
        ),
    )
    app = summary_app
    fixture = SimpleNamespace(ctx=_context(), revoked=False, sql=sql)

    async def session():
        async with AsyncSession(engine) as opened:
            yield opened

    async def tenant():
        if fixture.revoked:
            raise ForbiddenException(message="Not a member of this organization")
        return fixture.ctx

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_current_user] = lambda: fixture.ctx.user
    app.dependency_overrides[get_tenant_context] = tenant
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            yield fixture, client
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


async def _list(client, principal=10, path=_PATH):
    return await client.get(
        path, headers={"X-Organization-Id": str(principal)} if principal else {}
    )


@pytest.mark.asyncio
async def test_owner_projection_runs_bounded_selects_over_only_owned_rows(summary_api):
    fixture, client = summary_api
    first = await _list(client, path=f"{_PATH}?page=1&perPage=2")
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["pagination"] == {"page": 1, "perPage": 2, "total": 3, "totalPage": 2}
    assert data["items"] == [
        {
            "id": 1,
            "name": "A model",
            "owner_principal_id": 10,
            "backend": "vLLM",
            "desired_replicas": 3,
            "ready_replicas": 2,
        },
        {
            "id": 3,
            "name": "A role deployment",
            "owner_principal_id": 10,
            "backend": "Custom",
            "desired_replicas": None,
            "ready_replicas": None,
        },
    ]
    second = await _list(client, path=f"{_PATH}?page=2&perPage=2")
    assert second.status_code == 200
    assert second.json()["items"] == [
        {
            "id": 5,
            "name": "A legacy JSON null",
            "owner_principal_id": 10,
            "backend": None,
            "desired_replicas": 1,
            "ready_replicas": 0,
        }
    ]
    past_end = await _list(client, path=f"{_PATH}?page=3&perPage=2")
    assert past_end.json()["items"] == []
    assert all(set(item) == _FIELDS for item in data["items"])
    assert _SECRET_MARKER not in first.text
    assert "B model" not in first.text and "A deleted" not in first.text
    assert len(fixture.sql) == 6
    assert all(query.lstrip().upper().startswith("SELECT ") for query in fixture.sql)
    assert all(
        "models.env" not in query
        and "models.run_command" not in query
        and "models.backend_parameters" not in query
        for query in fixture.sql
    )


@pytest.mark.asyncio
async def test_explicit_admin_org_is_still_exact_scope_and_has_no_cross_org_rows(
    summary_api,
):
    fixture, client = summary_api
    fixture.ctx = _context(20, role=None, admin=True)
    result = await _list(client, principal=20)
    assert result.status_code == 200, result.text
    assert [row["id"] for row in result.json()["items"]] == [2]
    assert result.json()["items"][0]["backend"] == "Dynamo"


@pytest.mark.parametrize(
    "context,header,revoked",
    [
        (_context(role=OrgRole.MEMBER), 10, False),
        (_context(scope=None, role=None, admin=True), None, False),
        (_context(scope=7, role=None, personal=True), 7, False),
        (_context(scope=7, admin=True, personal=True), 7, False),
        (_context(kind=PrincipalType.SYSTEM), 10, False),
        (_context(), 20, False),
        (_context(), None, False),
        (_context(), 10, True),
    ],
)
@pytest.mark.asyncio
async def test_disallowed_contexts_fail_closed_before_sql(
    summary_api, context, header, revoked
):
    fixture, client = summary_api
    fixture.ctx = context
    fixture.revoked = revoked
    result = await _list(client, principal=header)
    assert result.status_code == 403, result.text
    assert fixture.sql == []


@pytest.mark.parametrize(
    "query,code",
    [
        ("page=0", 422),
        ("page=1001", 422),
        ("page=NaN", 422),
        ("perPage=51", 422),
        ("perPage=0", 422),
        ("watch=true", 422),
        ("perPage=1&perPage=2", 422),
        ("owner_principal_id=20", 422),
    ],
)
@pytest.mark.asyncio
async def test_bounds_and_query_allowlist_fail_before_sql(summary_api, query, code):
    fixture, client = summary_api
    result = await _list(client, path=f"{_PATH}?{query}")
    assert result.status_code == code, result.text
    assert fixture.sql == []


@pytest.mark.asyncio
async def test_repeated_scope_header_is_rejected_before_sql(summary_api):
    fixture, client = summary_api
    result = await client.get(
        _PATH, headers=[("X-Organization-Id", "10"), ("X-Organization-Id", "20")]
    )
    assert result.status_code == 403, result.text
    assert fixture.sql == []
