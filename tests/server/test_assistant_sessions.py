"""Multi-user integration tests using the login, tenant and assistant APIs."""

from contextlib import AsyncExitStack
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel, select

from tokenflash.api import exceptions, middlewares
from tokenflash.api.auth import SESSION_COOKIE_NAME
from tokenflash.config.config import Config
from tokenflash.routes import assistant, auth
from tokenflash.schemas import principals
from tokenflash.schemas.principals import (
    OrgRole,
    Principal,
    PrincipalMembership,
    PrincipalType,
)
from tokenflash.security import JWTManager
from tokenflash.server import cache, db
from tokenflash.server.assistant_workspace import HEADER
from tokenflash.server.passwords import set_password

BASE = "/v2/assistant"


async def _seed(password):
    async with db.async_session() as session:
        for uid, name in enumerate(("alice", "bob", "operator"), 1):
            session.add(
                Principal(id=uid, name=name, display_name=name, is_admin=uid == 3)
            )
        for pid in (4, 5):
            session.add(Principal(id=pid, name=f"org-{pid}", kind=PrincipalType.ORG))
        session.add(
            Principal(
                id=6,
                name=principals.AUTHENTICATED_PRINCIPAL_NAME,
                kind=PrincipalType.GROUP,
            )
        )
        await session.commit()
        for uid in range(1, 4):
            await set_password(session, uid, password)
        for uid, pid in ((1, 4), (2, 4), (1, 5)):
            session.add(
                PrincipalMembership(
                    parent_principal_id=pid, member_principal_id=uid, role=OrgRole.OWNER
                )
            )
        await session.commit()


def _application(tmp_path):
    cfg = Config(
        data_dir=str(tmp_path), advertise_address="127.0.0.1", gateway_mode="disabled"
    )
    app = FastAPI()
    app.state.server_config = cfg
    app.state.jwt_manager = JWTManager(cfg.jwt_secret_key)
    app.state.plugin_contexts = {}
    app.add_middleware(middlewares.RefreshTokenMiddleware)
    exceptions.register_handlers(app)
    app.include_router(auth.router, prefix="/auth")
    app.include_router(assistant.router, prefix=BASE)
    return app


def _org(pid):
    return {"X-Organization-Id": str(pid)} if pid is not None else {}


async def _scope(client, pid, role, count):
    response = await client.get(BASE + "/workspace", headers=_org(pid))
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    result = response.json()
    assert result["role"] == role
    assert len(result["skills"]) == count
    return {**_org(pid), HEADER: result["scope"]}


async def _run_clients(app, password, stack):
    async def login(name):
        transport = httpx.ASGITransport(app=app)
        client = await stack.enter_async_context(
            httpx.AsyncClient(transport=transport, base_url="https://localhost")
        )
        r = await client.post(
            "/auth/login", data={"username": name, "password": password}
        )
        assert r.status_code == 200
        return client

    alice, bob, admin = [await login(name) for name in ("alice", "bob", "operator")]
    first = await _scope(alice, 4, "owner", 19)
    others = [
        (bob, await _scope(bob, 4, "owner", 19)),
        (alice, await _scope(alice, 5, "owner", 19)),
        (alice, await _scope(alice, None, "personal", 5)),
        (admin, await _scope(admin, None, "admin", 20)),
        (admin, await _scope(admin, 4, "admin", 17)),
        (admin, await _scope(admin, 3, "admin", 4)),
    ]
    assert len({first[HEADER], *(h[HEADER] for _, h in others)}) == 7
    assert (await bob.get(BASE + "/workspace", headers=_org(5))).status_code in (
        403,
        404,
    )
    memory = BASE + "/memory"
    response = await alice.put(
        memory,
        headers=first,
        json={"days": 1, "preferences": {"favorites": ["gpu"], "style": "steps"}},
    )
    assert response.status_code == 200
    rev = response.json()["revision"]
    for client, headers in others:
        own = await client.get(memory, headers=headers)
        assert own.status_code == 200 and own.json()["preferences"] is None
        stale = await client.get(memory, headers={**headers, HEADER: first[HEADER]})
        assert stale.status_code == 409
        assert (
            await client.delete(memory, headers=headers, params={"revision": rev})
        ).status_code == 409
        access = await client.post(
            BASE + "/inspect", headers=headers, json={"kind": "access"}
        )
        assert access.status_code == 200 and access.json()["actions"] == []
    assert (await alice.get(memory, headers=first)).json()["revision"] == rev

    # An independent login cannot resume another login's pending card or
    # handoff. Only deliberately saved preferences are shared across logins.
    second = await login("alice")
    fresh = await _scope(second, 4, "owner", 19)
    assert fresh != first
    for endpoint in ("/models", "/mentions"):
        assert (await second.get(BASE + endpoint, headers=first)).status_code == 409
    assert (
        await second.post(
            BASE + "/test",
            headers=first,
            json={"source": "deployment", "model_id": 1, "model": "llm"},
        )
    ).status_code == 409
    assert (await second.get(memory, headers=first)).status_code == 409
    assert (await second.get(memory, headers=fresh)).json()["revision"] == rev
    token = alice.cookies[SESSION_COOKIE_NAME]
    logged_out = await alice.post("/auth/logout")
    assert logged_out.status_code in (200, 204)
    assert (
        await alice.get(
            memory, headers={**first, "Cookie": f"{SESSION_COOKIE_NAME}={token}"}
        )
    ).status_code == 401
    assert (await second.get(memory, headers=fresh)).status_code == 200

    async with db.async_session() as session:

        membership = (
            await session.exec(
                select(PrincipalMembership).where(
                    PrincipalMembership.member_principal_id == 1,
                    PrincipalMembership.parent_principal_id == 4,
                )
            )
        ).one()
        membership.role = OrgRole.MEMBER
        session.add(membership)
        await session.commit()
    assert (await second.get(memory, headers=fresh)).status_code == 409
    member = await _scope(second, 4, "member", 5)
    assert (await second.get(memory, headers=member)).json()["preferences"] is None
    for kind in ("gpu", "team_usage", "health"):
        r = await second.post(BASE + "/inspect", headers=member, json={"kind": kind})
        assert r.status_code == 403
    # Both plain and streaming turns must reject the check before resolving
    # an inference target, opening a stream or invoking a model.
    for path in ("/chat", "/chat/stream"):
        turn = {
            "messages": [{"role": "user", "content": "还有多少可用显存？"}],
            "selection": {"source": "deployment", "model_id": 1, "model": "test"},
            "workspace_scope": member[HEADER],
            "inspection": "gpu",
        }
        assert (
            await second.post(BASE + path, headers=member, json=turn)
        ).status_code == 403
        turn.pop("inspection")
        assert (
            await second.post(BASE + path, headers=member, json=turn)
        ).status_code == 403
        turn.pop("workspace_scope")
        assert (
            await second.post(BASE + path, headers=_org(4), json=turn)
        ).status_code == 409


@pytest.mark.asyncio
async def test_real_logins_organization_membership_sessions_and_demotion(
    monkeypatch, tmp_path
):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(principals, "_AUTHENTICATED_PRINCIPAL_ID", None)
    monkeypatch.setattr(principals, "_AUTHENTICATED_PRINCIPAL_ID_INITIALIZED", False)
    await cache.cache.clear()
    try:
        app = _application(tmp_path)
        async with engine.begin() as connection:
            await connection.run_sync(SQLModel.metadata.create_all)
        password = "Test!7" + uuid4().hex
        await _seed(password)
        async with AsyncExitStack() as stack:
            await _run_clients(app, password, stack)
    finally:
        await cache.cache.clear()
        await engine.dispose()
