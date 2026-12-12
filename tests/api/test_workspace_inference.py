"""Offline ASGI policy fixtures only; no public router or upstream is attached."""

from contextlib import asynccontextmanager
from dataclasses import asdict
from functools import partial

from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, ConfigDict, Field
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.exceptions import ServiceUnavailableException, register_handlers
from gpustack.api.workspace_chat_adapter import CompletedText, run_workspace_text_chat
from gpustack.api.tenant import TenantContext
from gpustack.api.workspace_route_lookup import resolve_published_workspace_route
from gpustack.api.workspace_target_lookup import select_workspace_local_target
from gpustack.api.workspace_inference import (
    CanonicalRoute,
    authorize_workspace_inference,
)
from gpustack.schemas.api_keys import ApiKey, PermissionScope
from gpustack.schemas.cluster_access import ClusterAccess
from gpustack.schemas.clusters import Cluster
from gpustack.schemas.links import ModelRoutePrincipalLink
from gpustack.schemas.model_routes import AccessPolicyEnum, ModelRoute, ModelRouteTarget
from gpustack.schemas.model_usage import OperationEnum
from gpustack.schemas import principals
from gpustack.schemas.principals import (
    OrgRole,
    Principal,
    PrincipalMembership,
    PrincipalType,
)
from gpustack.schemas.stmt import (
    model_user_after_create_view_stmt,
    principal_users_after_create_view_stmt,
)


class FixtureChat(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: str = Field(max_length=100)
    prompt: str = Field(max_length=300)


async def _select_target(state, session, decision):
    state["selections"].append(decision)
    if state.get("owner_changes_after_admission"):
        await session.exec(
            text("UPDATE model_routes SET owner_principal_id=20 WHERE id=:id"),
            params={"id": decision.route.id},
        )
    return await select_workspace_local_target(session, decision)


def _register_fixture_chat(app, state, engine):
    @asynccontextmanager
    async def open_chat_session():
        assert not state.get("session_open", False)
        state["session_open"] = True
        try:
            async with AsyncSession(engine) as session:
                yield session
        finally:
            state["session_open"] = False

    async def resolve_unique(session, name):
        state["resolved"].append(name)
        route = await resolve_published_workspace_route(session, name)
        if route is not None and state.get("rename_between_checks"):
            await session.exec(
                text("UPDATE model_routes SET name = 'changed' WHERE id = :route_id"),
                params={"route_id": route.id},
            )
        return route

    async def dispatch(selection, prompt):
        assert not state["session_open"]
        state["dispatched"].append((selection, prompt))
        if state["dispatch_failure"]:
            raise ServiceUnavailableException(message="Synthetic dispatch failure")
        input_tokens = -1 if state["invalid_completion"] else 2
        return CompletedText("fixture reply", input_tokens, 4)

    async def record(decision, result):
        assert not state["session_open"]
        state["sink_attempts"].append(decision)
        if state["receipt_failure"]:
            raise ServiceUnavailableException(message="Synthetic receipt failure")
        state["recorded"].append((decision, result))

    @app.post("/fixture/chat")
    async def chat(request: Request, body: FixtureChat):
        request.state.api_key = state["key"]
        request.state.internal_inference = state["internal"]
        opt_in = {} if "enabled" not in state else {"enabled": state["enabled"]}
        return await run_workspace_text_chat(
            request=request,
            actor=state["actor"],
            open_session=open_chat_session,
            model=body.model,
            prompt=body.prompt,
            resolve_unique=resolve_unique,
            select_target=partial(_select_target, state),
            dispatch=dispatch,
            record=record,
            **opt_in,
        )


@pytest_asyncio.fixture
async def fixture(monkeypatch):
    # The common resolver caches this installation ID; keep that cache
    # inside the fixture so other suites never inherit a synthetic ID.
    monkeypatch.setattr(principals, "_PLATFORM_PRINCIPAL_ID", 1)
    monkeypatch.setattr(principals, "_PLATFORM_PRINCIPAL_ID_INITIALIZED", False)
    monkeypatch.setattr(principals, "_AUTHENTICATED_PRINCIPAL_ID", 0)
    monkeypatch.setattr(principals, "_AUTHENTICATED_PRINCIPAL_ID_INITIALIZED", False)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        Principal,
        PrincipalMembership,
        Cluster,
        ClusterAccess,
        ModelRoute,
        ModelRoutePrincipalLink,
        ModelRouteTarget,
    ]
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync: SQLModel.metadata.create_all(
                sync, tables=[model.__table__ for model in tables]
            )
        )
        # ORM indexes are declared with PG-only predicates. In SQLite
        # emulate the real per-kind active-name partition, not global uniqueness.
        for kind in ("user", "org", "group"):
            index = f"uix_principals_{kind}_name"
            await connection.exec_driver_sql(f"DROP INDEX {index}")
            await connection.exec_driver_sql(
                f"CREATE UNIQUE INDEX {index} ON principals(name) "
                f"WHERE kind = '{kind.upper()}' AND deleted_at IS NULL"
            )
        # The projection uses only the real model identity/soft-delete columns.
        await connection.exec_driver_sql(
            "CREATE TABLE models (id INTEGER PRIMARY KEY, owner_principal_id INTEGER, "
            "name TEXT, deleted_at TEXT)"
        )
        await connection.exec_driver_sql(
            "INSERT INTO models VALUES (?, ?, ?, NULL)",
            [(200, 50, "local"), (201, 10, "local"), (202, 20, "local")],
        )
        await connection.exec_driver_sql(principal_users_after_create_view_stmt())
        await connection.exec_driver_sql(model_user_after_create_view_stmt("sqlite"))

    def principal(id, kind, name, **kwargs):
        return Principal(id=id, kind=kind, name=name, **kwargs)

    user = principal(7, PrincipalType.USER, "fixture-user")
    state = {
        "actor": user,
        "key": None,
        "route": CanonicalRoute(101, 10),
        "operation": OperationEnum.CHAT_COMPLETION,
        "internal": False,
        "cached": None,
        "accepted": [],
        "resolved": [],
        "dispatched": [],
        "sink_attempts": [],
        "selections": [],
        "recorded": [],
        "dispatch_failure": False,
        "receipt_failure": False,
        "invalid_completion": False,
    }
    async with AsyncSession(engine, expire_on_commit=False) as session:
        session.add_all(
            [
                user,
                principal(50, PrincipalType.ORG, principals.PLATFORM_PRINCIPAL_NAME),
                principal(8, PrincipalType.USER, "fixture-admin", is_admin=True),
                principal(9, PrincipalType.SYSTEM, "fixture-system"),
                principal(10, PrincipalType.ORG, "orga"),
                principal(20, PrincipalType.ORG, "orgb"),
                principal(30, PrincipalType.GROUP, "group"),
                principal(31, PrincipalType.GROUP, "orga"),
                principal(40, PrincipalType.GROUP, "system/authenticated"),
            ]
        )
        session.add_all(
            [
                PrincipalMembership(
                    parent_principal_id=10, member_principal_id=7, role=OrgRole.MEMBER
                ),
                PrincipalMembership(
                    parent_principal_id=20, member_principal_id=30, role=OrgRole.OWNER
                ),
                PrincipalMembership(parent_principal_id=30, member_principal_id=7),
            ]
        )
        session.add_all(
            [
                ModelRoute(
                    id=100,
                    owner_principal_id=50,
                    name="base",
                    access_policy=AccessPolicyEnum.AUTHED,
                ),
                ModelRoute(
                    id=101,
                    owner_principal_id=10,
                    name="same",
                    access_policy=AccessPolicyEnum.ALLOWED_PRINCIPALS,
                ),
                ModelRoute(
                    id=102,
                    owner_principal_id=20,
                    name="same",
                    access_policy=AccessPolicyEnum.ALLOWED_PRINCIPALS,
                ),
                ModelRoute(
                    id=103,
                    owner_principal_id=20,
                    name="shared",
                    access_policy=AccessPolicyEnum.AUTHED,
                ),
                ModelRoute(
                    id=104,
                    owner_principal_id=20,
                    name="grp",
                    access_policy=AccessPolicyEnum.ALLOWED_PRINCIPALS,
                ),
                ModelRoute(
                    id=105,
                    owner_principal_id=20,
                    name="cross",
                    access_policy=AccessPolicyEnum.ALLOWED_PRINCIPALS,
                ),
            ]
        )
        session.add_all(
            [
                ModelRoutePrincipalLink(route_id=101, principal_id=10),
                ModelRoutePrincipalLink(route_id=102, principal_id=20),
                ModelRoutePrincipalLink(route_id=104, principal_id=30),
                ModelRoutePrincipalLink(route_id=105, principal_id=10),
            ]
        )
        session.add_all(
            [
                ModelRoute(id=106, owner_principal_id=31, name="same"),
                ModelRoute(id=107, owner_principal_id=7, name="wrong"),
                ModelRoute(id=108, owner_principal_id=9, name="wrong"),
                ModelRoute(id=109, owner_principal_id=31, name="wrong"),
            ]
        )
        session.add_all(
            [
                ModelRouteTarget(
                    id=route_id + 200,
                    route_id=route_id,
                    model_id=model_id,
                    name="local-link",
                    route_name=route_name,
                )
                for route_id, model_id, route_name in [
                    (100, 200, "base"),
                    (101, 201, "same"),
                    (102, 202, "same"),
                    (103, 202, "shared"),
                    (104, 202, "grp"),
                    (105, 202, "cross"),
                ]
            ]
        )
        await session.commit()

    app = FastAPI()
    register_handlers(app)

    @app.post("/fixture/admit")
    async def admit(request: Request):
        request.state.api_key = state["key"]
        request.state.internal_inference = state["internal"]
        if state["cached"] is not None:
            request.state.tenant_context = state["cached"]
        async with AsyncSession(engine) as session:
            decision = await authorize_workspace_inference(
                request=request,
                actor=state["actor"],
                route=state["route"],
                operation=state["operation"],
                session=session,
            )
        state["accepted"].append(decision)
        return asdict(decision)

    _register_fixture_chat(app, state, engine)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://fixture"
    ) as client:
        yield client, state, engine
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scope,id,owner,expected",
    [
        (10, 101, 10, 200),
        (20, 102, 20, 200),
        (10, 102, 20, 404),  # Distinct canonical routes with the same raw label.
        (10, 101, 20, 404),  # Trusted ref must match exact persisted owner.
        (7, 101, 10, 404),
        (7, 104, 20, 200),  # Group-mediated grants belong in Personal.
        (20, 104, 20, 404),
        (10, 105, 20, 200),  # Shared grant keeps owner distinct from consumer.
        (20, 105, 20, 404),  # My Models visibility: ownership alone is not a grant.
        (10, 103, 20, 200),
        (20, 103, 20, 200),
        (7, 103, 20, 200),
        (8, 103, 20, 403),  # Cannot act as another human principal.
    ],
)
async def test_visibility(fixture, scope, id, owner, expected):
    client, state, _ = fixture
    state["route"] = CanonicalRoute(id, owner)
    response = await client.post(
        "/fixture/admit", headers={"X-Organization-Id": str(scope)}
    )
    assert response.status_code == expected, response.text
    if expected == 200:
        assert response.json() == {
            "actor_id": 7,
            "consumer_principal_id": scope,
            "route": {"id": id, "owner_principal_id": owner},
            "operation": "chat_completion",
            "api_key_id": None,
        }
    else:
        assert not state["accepted"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value",
    [None, "", "01", "-1", "１０", "2147483648", "10,20", " 10", "+10", "duplicate"],
)
async def test_explicit_scope_syntax(fixture, value):
    client, state, _ = fixture
    headers = [] if value is None else [(b"x-organization-id", value.encode())]
    if value == "duplicate":
        headers = [(b"x-organization-id", b"10"), (b"x-organization-id", b"10")]
    response = await client.post("/fixture/admit", headers=headers)
    assert response.status_code == 400, response.text
    assert not state["accepted"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "owner,user,permission,names,expected",
    [
        (10, 7, PermissionScope.INFERENCE, ["orga/same"], 200),
        (10, 7, PermissionScope.ALL, [], 200),
        (10, 7, PermissionScope.INFERENCE, ["same"], 404),
        (10, 7, PermissionScope.INFERENCE, ["orgb/same"], 404),
        (10, 7, PermissionScope.MANAGEMENT, [], 403),
        (20, 7, PermissionScope.INFERENCE, [], 403),
        (None, 7, PermissionScope.INFERENCE, [], 403),
        (10, 8, PermissionScope.INFERENCE, [], 403),
    ],
)
async def test_key_intersection(fixture, owner, user, permission, names, expected):
    client, state, _ = fixture
    state["key"] = ApiKey(
        id=111,
        owner_principal_id=owner,
        user_id=user,
        scope=[permission],
        allowed_model_names=names,
    )
    response = await client.post("/fixture/admit", headers={"X-Organization-Id": "10"})
    assert response.status_code == expected, response.text
    if expected == 200:
        assert response.json()["api_key_id"] == 111
    else:
        assert not state["accepted"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change,status",
    [
        (
            "UPDATE principal_memberships SET deleted_at='2026-12-12' "
            "WHERE parent_principal_id=10",
            403,
        ),
        (
            "UPDATE model_route_principals SET deleted_at='2026-12-12' WHERE route_id=101",
            404,
        ),
        ("UPDATE model_routes SET deleted_at='2026-12-12' WHERE id=101", 404),
        ("UPDATE principals SET deleted_at='2026-12-12' WHERE id=10", 404),
    ],
)
async def test_next_request_revalidates(fixture, change, status):
    client, state, engine = fixture
    headers = {"X-Organization-Id": "10"}
    assert (await client.post("/fixture/admit", headers=headers)).status_code == 200
    async with engine.begin() as connection:
        await connection.exec_driver_sql(change)
    assert (await client.post("/fixture/admit", headers=headers)).status_code == status
    assert len(state["accepted"]) == 1


@pytest.mark.asyncio
async def test_admin_explicit_and_separate_benchmark(fixture):
    client, state, _ = fixture
    headers = {"X-Organization-Id": "10"}
    state["actor"] = Principal(id=8, kind=PrincipalType.USER, is_admin=True)
    assert (await client.post("/fixture/admit", headers=headers)).status_code == 200
    assert (await client.post("/fixture/admit")).status_code == 400
    state["route"] = CanonicalRoute(102, 20)
    assert (await client.post("/fixture/admit", headers=headers)).status_code == 404
    state["operation"] = OperationEnum.EMBEDDING
    assert (await client.post("/fixture/admit", headers=headers)).status_code == 403
    state["operation"] = OperationEnum.CHAT_COMPLETION
    state["actor"] = Principal(id=9, kind=PrincipalType.SYSTEM)
    state["internal"] = True
    assert (await client.post("/fixture/admit", headers=headers)).status_code == 403
    assert len(state["accepted"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cached_id,cached_actor,cached_admin,role",
    [
        (20, 7, False, OrgRole.OWNER),
        (10, 8, False, OrgRole.OWNER),
        (10, 7, True, OrgRole.OWNER),
        (10, 7, False, None),
        (None, 7, False, None),
    ],
)
async def test_reject_preexisting_context_mismatch(
    fixture, cached_id, cached_actor, cached_admin, role
):
    client, state, _ = fixture
    state["cached"] = TenantContext(
        user=Principal(id=cached_actor, kind=PrincipalType.USER),
        is_platform_admin=cached_admin,
        current_principal_id=cached_id,
        org_role=role,
    )
    response = await client.post("/fixture/admit", headers={"X-Organization-Id": "10"})
    assert response.status_code == 403
    assert not state["accepted"]


_CHAT = "/fixture/chat"
_BODY = {"model": "orga/same", "prompt": "fixture prompt"}
_A = {"X-Organization-Id": "10"}


def _assert_no_effects(state):
    assert not state["dispatched"]
    assert not state["selections"]
    assert not state["sink_attempts"]
    assert not state["recorded"]


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [None, False, "true", 1])
async def test_dummy_chat_default_closed(fixture, enabled):
    client, state, _ = fixture
    if enabled is not None:
        state["enabled"] = enabled
    response = await client.post(_CHAT, headers=_A, json=_BODY)
    assert response.status_code == 404
    assert not state["resolved"]
    _assert_no_effects(state)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model,headers,expected",
    [
        ("same", _A, 404),
        ("no-such-model", _A, 404),
        ("orgb/same", _A, 404),
        ("orga/same", {"X-Organization-Id": "20"}, 404),
        ("orga/same", {"X-Organization-Id": "8"}, 403),
        ("orga/same", {"X-Organization-Id": "10,20"}, 400),
        ("orga/same", {}, 400),
        ("", _A, 400),
    ],
)
async def test_dummy_chat_denies_without_effects(fixture, model, headers, expected):
    client, state, _ = fixture
    state["enabled"] = True
    response = await client.post(_CHAT, headers=headers, json={**_BODY, "model": model})
    assert response.status_code == expected, response.text
    _assert_no_effects(state)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra", [{"stream": False}, {"route_id": 103}, {"enabled": True}]
)
async def test_dummy_chat_unsupported_body(fixture, extra):
    client, state, _ = fixture
    state["enabled"] = True
    response = await client.post(_CHAT, headers=_A, json={**_BODY, **extra})
    assert response.status_code == 422
    assert not state["resolved"]
    _assert_no_effects(state)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model,id,owner",
    [("orga/same", 101, 10), ("orgb/shared", 103, 20), ("orgb/cross", 105, 20)],
)
async def test_dummy_chat_uses_one_admission_for_dispatch_and_receipt(
    fixture, model, id, owner
):
    client, state, _ = fixture
    state["enabled"] = True
    response = await client.post(_CHAT, headers=_A, json={**_BODY, "model": model})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "text": "fixture reply",
        "input_tokens": 2,
        "output_tokens": 4,
    }
    assert state["resolved"] == [model]
    [(dispatched, prompt)] = state["dispatched"]
    [(receipt_decision, completion)] = state["recorded"]
    assert state["sink_attempts"] == [receipt_decision]
    assert dispatched.decision is receipt_decision
    assert dispatched.decision.actor_id == 7
    assert dispatched.decision.consumer_principal_id == 10
    assert dispatched.decision.route == CanonicalRoute(id, owner)
    assert dispatched.decision.operation is OperationEnum.CHAT_COMPLETION
    assert prompt == _BODY["prompt"]
    assert completion == CompletedText("fixture reply", 2, 4)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure,attempts",
    [("dispatch_failure", 0), ("invalid_completion", 0), ("receipt_failure", 1)],
)
async def test_dummy_chat_failures_have_no_success_receipt(fixture, failure, attempts):
    client, state, _ = fixture
    state["enabled"] = True
    state[failure] = True
    response = await client.post(_CHAT, headers=_A, json=_BODY)
    assert response.status_code == 503
    assert "text" not in response.json()
    assert len(state["dispatched"]) == 1
    assert len(state["sink_attempts"]) == attempts
    assert not state["recorded"]


@pytest.mark.asyncio
async def test_dummy_chat_membership_revoked_on_next_request(fixture):
    client, state, engine = fixture
    state["enabled"] = True
    assert (await client.post(_CHAT, headers=_A, json=_BODY)).status_code == 200
    async with engine.begin() as connection:
        await connection.exec_driver_sql(
            "UPDATE principal_memberships SET deleted_at='2026-12-12' "
            "WHERE parent_principal_id=10 AND member_principal_id=7"
        )
    denied = await client.post(_CHAT, headers=_A, json=_BODY)
    assert denied.status_code == 403
    assert state["resolved"] == ["orga/same"]
    assert (
        len(state["recorded"])
        == len(state["dispatched"])
        == len(state["sink_attempts"])
        == 1
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("header", [None, "10,20", "8"])
async def test_invalid_scope_never_resolves_any_model(fixture, header):
    client, state, _ = fixture
    state["enabled"] = True
    headers = {} if header is None else {"X-Organization-Id": header}

    replies = [
        await client.post(_CHAT, headers=headers, json={**_BODY, "model": name})
        for name in ("orga/same", "missing", "same", "orga//same", "")
    ]
    assert len({(reply.status_code, reply.content) for reply in replies}) == 1
    assert replies[0].status_code == (403 if header == "8" else 400)
    assert not state["resolved"]
    _assert_no_effects(state)


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["key", "system"])
async def test_invalid_credential_never_resolves_model(fixture, invalid):
    client, state, _ = fixture
    state["enabled"] = True
    if invalid == "system":
        state["actor"] = Principal(id=9, kind=PrincipalType.SYSTEM)
        state["internal"] = True
    else:
        state["key"] = ApiKey(
            id=111, owner_principal_id=20, user_id=7, scope=[PermissionScope.INFERENCE]
        )
    for name in ("orga/same", "missing"):
        response = await client.post(_CHAT, headers=_A, json={**_BODY, "model": name})
        assert response.status_code == 403
    assert not state["resolved"]
    _assert_no_effects(state)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,scope,expected_id",
    [
        ("orga/same", "10", 101),
        ("orgb/same", "20", 102),
        ("base", "10", 100),
        ("same", "20", None),
        ("default/base", "10", None),
        ("ORGA/same", "10", None),
        ("orga/SAME", "10", None),
        ("orga//same", "10", None),
        ("orga/same ", "10", None),
        ("/same", "10", None),
    ],
)
async def test_sql_lookup_exact_published_name(fixture, name, scope, expected_id):
    client, state, _ = fixture
    state["enabled"] = True
    result = await client.post(
        _CHAT, headers={"X-Organization-Id": scope}, json={**_BODY, "model": name}
    )
    if expected_id is None:
        assert result.status_code == 404
        _assert_no_effects(state)
    else:
        assert result.status_code == 200, result.text
        [(decision, _)] = state["dispatched"]
        assert decision.decision.route.id == expected_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change,replacement",
    [
        ("UPDATE model_routes SET name='newname' WHERE id=101", "orga/newname"),
        ("UPDATE principals SET name='renamed' WHERE id=10", "renamed/same"),
        ("UPDATE model_routes SET deleted_at='2026-12-12' WHERE id=101", None),
        ("UPDATE principals SET deleted_at='2026-12-12' WHERE id=10", None),
    ],
)
async def test_sql_catalog_change_no_stale_route(fixture, change, replacement):
    client, state, engine = fixture
    state["enabled"] = True
    assert (await client.post(_CHAT, headers=_A, json=_BODY)).status_code == 200
    async with engine.begin() as connection:
        await connection.exec_driver_sql(change)
    assert (await client.post(_CHAT, headers=_A, json=_BODY)).status_code == 404
    assert len(state["dispatched"]) == 1
    if replacement is not None:
        new = await client.post(_CHAT, headers=_A, json={**_BODY, "model": replacement})
        assert new.status_code == 200
        assert state["dispatched"][-1][0].decision.route.id == 101


@pytest.mark.asyncio
async def test_sql_duplicate_published_id_never_selects_first(fixture):
    client, state, engine = fixture
    state["enabled"] = True
    async with AsyncSession(engine) as session:
        session.add(ModelRoute(id=110, owner_principal_id=10, name="same"))
        await session.commit()
    assert (await client.post(_CHAT, headers=_A, json=_BODY)).status_code == 404
    _assert_no_effects(state)


@pytest.mark.asyncio
async def test_route_renamed_between_lookup_and_authorize_is_not_dispatched(fixture):
    client, state, _ = fixture
    state["enabled"] = True
    state["rename_between_checks"] = True
    assert (await client.post(_CHAT, headers=_A, json=_BODY)).status_code == 404
    assert state["resolved"] == ["orga/same"]
    _assert_no_effects(state)


@pytest.mark.asyncio
@pytest.mark.parametrize("route,owner", [(107, 7), (108, 9), (109, 31)])
async def test_canonical_authorization_rejects_non_org_route_owner(
    fixture, route, owner
):
    client, state, _ = fixture
    state["route"] = CanonicalRoute(route, owner)
    result = await client.post("/fixture/admit", headers=_A)
    assert result.status_code == 404
    assert not state["accepted"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name", ["fixture-user/wrong", "fixture-system/wrong", "orga/wrong"]
)
async def test_published_lookup_rejects_non_org_route_owner(fixture, name):
    client, state, _ = fixture
    state["enabled"] = True
    result = await client.post(_CHAT, headers=_A, json={**_BODY, "model": name})
    assert result.status_code == 404
    _assert_no_effects(state)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "label,scope,route_id,target_id,model_id,owner",
    [
        ("orga/same", "10", 101, 301, 201, 10),
        ("orgb/same", "20", 102, 302, 202, 20),
        ("orgb/shared", "10", 103, 303, 202, 20),
        ("orgb/cross", "10", 105, 305, 202, 20),
    ],
)
async def test_target_selection_is_canonical(
    fixture, label, scope, route_id, target_id, model_id, owner
):
    client, state, _ = fixture
    state["enabled"] = True
    result = await client.post(
        _CHAT, headers={"X-Organization-Id": scope}, json={**_BODY, "model": label}
    )
    assert result.status_code == 200, result.text
    [(selection, _)] = state["dispatched"]
    assert selection.decision.route == CanonicalRoute(route_id, owner)
    assert selection.decision.consumer_principal_id == int(scope)
    assert selection.route_target_id == target_id
    assert selection.model_id == model_id
    assert selection.decision is state["recorded"][0][0] is state["selections"][0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        "DELETE FROM model_route_targets WHERE id=301",
        "UPDATE model_route_targets SET deleted_at='2026-12-12' WHERE id=301",
        "UPDATE model_route_targets SET state='UNAVAILABLE' WHERE id=301",
        "UPDATE model_route_targets SET model_id=999 WHERE id=301",
        "UPDATE model_route_targets SET model_id=202 WHERE id=301",
        "UPDATE model_route_targets SET model_id=NULL, provider_id=3 WHERE id=301",
        "UPDATE model_route_targets SET provider_id=3 WHERE id=301",
        "UPDATE model_route_targets SET overridden_model_name='local:lora' WHERE id=301",
        "UPDATE models SET deleted_at='2026-12-12' WHERE id=201",
    ],
)
async def test_unusable_local_target_never_dispatched(fixture, change):
    client, state, engine = fixture
    state["enabled"] = True
    async with engine.begin() as connection:
        await connection.exec_driver_sql(change)
    result = await client.post(_CHAT, headers=_A, json=_BODY)
    assert result.status_code == 503, result.text
    assert len(state["selections"]) == 1
    assert not state["dispatched"]
    assert not state["recorded"]


@pytest.mark.asyncio
@pytest.mark.parametrize("sibling_id", [201, 202, 999])
async def test_two_active_links_never_picks_first(fixture, sibling_id):
    client, state, engine = fixture
    state["enabled"] = True
    async with AsyncSession(engine) as session:
        session.add(
            ModelRouteTarget(
                id=330,
                route_id=101,
                route_name="same",
                name="duplicate",
                model_id=sibling_id,
            )
        )
        await session.commit()
    response = await client.post(_CHAT, headers=_A, json=_BODY)
    assert response.status_code == 503
    assert len(state["selections"]) == 1
    assert not state["dispatched"]
    assert not state["sink_attempts"]


@pytest.mark.asyncio
async def test_target_selection_never_uses_stale_denormalized_names(fixture):
    client, state, engine = fixture
    state["enabled"] = True
    async with engine.begin() as connection:
        await connection.exec_driver_sql(
            "UPDATE model_route_targets SET route_name='old' WHERE id=301"
        )
        await connection.exec_driver_sql(
            "UPDATE models SET name='renamed' WHERE id=201"
        )
    response = await client.post(_CHAT, headers=_A, json=_BODY)
    assert response.status_code == 200
    [(selection, _)] = state["dispatched"]
    assert selection.route_target_id == 301 and selection.model_id == 201
    assert state["resolved"] == ["orga/same"]


@pytest.mark.asyncio
async def test_target_rejects_owner_change_after_admission(fixture):
    client, state, _ = fixture
    state["enabled"] = True
    state["owner_changes_after_admission"] = True
    result = await client.post(_CHAT, headers=_A, json=_BODY)
    assert result.status_code == 503
    assert len(state["selections"]) == 1
    assert not state["dispatched"]
    assert not state["sink_attempts"]
