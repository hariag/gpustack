"""The security projection is server-side, low noise and credential free."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import Request, Response

from tokenflash.api import management_audit as audit
from tokenflash.api.access_audit import (
    access_event,
    bind_change,
    remember_actor,
    remember_login_attempt,
)
from tokenflash.api.auth import authorize_login
from tokenflash.api.exceptions import ForbiddenException
from tokenflash.routes import auth
from tokenflash.schemas.principals import PrincipalType


def _request(path, method="GET"):
    return Request(
        {
            "type": "http",
            "path": path,
            "method": method,
            "scheme": "https",
            "headers": [
                (b"authorization", b"Bearer private"),
                (b"cookie", b"private"),
                (b"user-agent", b"private"),
                (b"x-tokenflash-organization", b"456"),
            ],
            "query_string": b"password=private",
            "client": ("127.0.0.1", 1234),
            "app": SimpleNamespace(state=SimpleNamespace(plugin_contexts={})),
        }
    )


@pytest.fixture
def records(monkeypatch):
    events = []
    monkeypatch.setattr(audit, "_schedule_persist", events.append)
    return events


@pytest.mark.parametrize(
    "path,method,category,action",
    [
        ("/auth/login", "POST", "login", "auth.login"),
        ("/auth/logout", "POST", "login", "auth.logout"),
        ("/auth/ldap/login", "POST", "login", "auth.ldap"),
        ("/auth/saml/callback", "POST", "login", "auth.saml"),
        ("/auth/oidc/callback", "GET", "login", "auth.oidc"),
        ("/auth/cas/callback", "GET", "login", "auth.cas"),
        ("/auth/update-password", "POST", "permission", "password.update"),
        ("/v2/organizations/17/members/9", "PUT", "permission", "membership.update"),
        ("/v2/groups/12/members", "POST", "permission", "group_member.create"),
        ("/v2/users/11/activation", "PATCH", "permission", "activation.update"),
        ("/v2/api-keys/21/rotate", "POST", "permission", "key_rotation.update"),
        ("/v2/ip-access-rules/9", "DELETE", "permission", "ip_rule.delete"),
        ("/v2/clusters/7/access", "POST", "permission", "cluster_access.create"),
        (
            "/v2/system/settings/authentication",
            "PATCH",
            "permission",
            "authentication.update",
        ),
        ("/v2/users", "GET", "access", "user.read"),
        ("/v2/organizations/14/members", "GET", "access", "membership.read"),
        ("/v2/audit/access/export", "POST", "access", "export.read"),
        ("/v2/billing/report", "GET", "access", "billing.read"),
    ],
)
def test_capture_management_activity_without_secrets(
    path, method, category, action, records
):
    request = _request(path, method)
    request.state.user = SimpleNamespace(id=13, name="alice", kind=PrincipalType.USER)
    request.state.api_key = SimpleNamespace(id=15, name="private")
    audit._capture_outcome(request, Response(status_code=200))
    assert len(records) == 1
    row = records[0]
    assert (row["actor_id"], row["actor_name"], row["actor_kind"]) == (
        13,
        "alice",
        "user",
    )
    assert (row["category"], row["action"], row["result"]) == (
        category,
        action,
        "success",
    )
    assert "private" not in str(row)
    assert row["tenant_principal_id"] != 456


@pytest.mark.parametrize(
    "path,method",
    [
        ("/v2/models/5", "PUT"),
        ("/v2/model-routes", "POST"),
        ("/v2/model-providers", "GET"),
        ("/v2/models/2/access", "POST"),
        ("/v2/users/me/models", "GET"),
        ("/v1/chat/completions", "POST"),
        ("/v2/usage/requests", "GET"),
        ("/v2/worker-status", "POST"),
        ("/v2/audit/access", "GET"),
        ("/v2/audit/management/meta", "GET"),
        ("/v2/users/me", "GET"),
        ("/auth/oidc/login", "GET"),
        ("/auth/config", "GET"),
    ],
)
def test_exclude_models_heartbeats_and_page_bootstrap(path, method):
    assert access_event(_request(path, method), 200, {}) is None


@pytest.mark.asyncio
async def test_login_is_attributed_without_hooks_and_attempt_is_unverified(records):
    request = _request("/auth/login", "POST")
    user = SimpleNamespace(id=5, name="alice", kind=PrincipalType.USER, is_active=True)
    remember_login_attempt(request, "Alice")
    await authorize_login(request, None, user)
    user.name = "later"
    audit._capture_outcome(request, Response(status_code=200))
    assert (records[0]["actor_name"], records[0]["actor_id"]) == ("alice", 5)
    denied = _request("/auth/login", "POST")
    remember_login_attempt(denied, "alice")
    audit._capture_outcome(denied, Response(status_code=401))
    assert records[1]["actor_id"] is None
    assert records[1]["actor_name"] == "alice"
    assert records[1]["result"] == "denied"


@pytest.mark.asyncio
async def test_redirect_after_policy_denial_is_not_a_login(records):
    request = _request("/auth/cas/callback")
    remember_actor(
        request, SimpleNamespace(id=1, name="alice", kind=PrincipalType.USER)
    )
    request.state.audit_login_failure = "denied"
    audit._capture_outcome(request, Response(status_code=303))
    assert records[0]["result"] == "denied"
    assert records[0]["actor_id"] is None


def test_membership_projection_is_scoped_only_after_authorization(records):
    req = _request("/v2/organizations/17/members/8", "PUT")
    req.state.tenant_context = SimpleNamespace(current_principal_id=29)
    bind_change(
        req,
        8,
        "member",
        owner_id=17,
        tenant_name="A",
        before={"role": "member", "name": "private"},
        after={"role": "owner", "password": "private"},
    )
    audit._capture_outcome(req, Response(status_code=200))
    row = records[0]
    assert row["tenant_principal_id"] == 17
    assert row["resource_name"] == "member"
    assert row["before_redacted"] == {"role": "member"}
    assert row["after_redacted"] == {"role": "owner"}
    audit._capture_outcome(req, Response(status_code=403))
    assert records[1]["tenant_principal_id"] is None
    assert records[1]["after_redacted"] is None
    assert records[1]["resource_name"] is None


@pytest.mark.asyncio
async def test_propagate_500_once_and_do_not_log_exception(records):
    req = _request("/v2/groups")
    with pytest.raises(RuntimeError):
        await audit.ManagementAuditMiddleware(None).dispatch(
            req, AsyncMock(side_effect=RuntimeError("private"))
        )
    assert len(records) == 1
    assert records[0]["result"] == "error"
    assert "private" not in str(records)


@pytest.mark.asyncio
async def test_ldap_denial_precedes_group_sync_and_cookie(monkeypatch):
    from tokenflash.server import ldap_auth

    req = _request("/auth/ldap/login", "POST")
    req.app.state.server_config = SimpleNamespace(
        external_auth_type=auth.AuthProviderEnum.LDAP,
        ldap_group_sync_enabled=True,
        external_auth_default_inactive=False,
    )
    identity = SimpleNamespace(username="alice", full_name="Alice", groups=["A"])
    user = SimpleNamespace(id=5, name="alice", is_active=True)
    monkeypatch.setattr(
        ldap_auth, "authenticate_ldap", AsyncMock(return_value=identity)
    )
    monkeypatch.setattr(
        auth, "_resolve_or_provision_external_user", AsyncMock(return_value=user)
    )
    monkeypatch.setattr(
        auth, "authorize_login", AsyncMock(side_effect=ForbiddenException())
    )
    sync = AsyncMock()
    monkeypatch.setattr(auth, "sync_user_group_memberships", sync)
    response = Response()
    with pytest.raises(ForbiddenException):
        await auth.ldap_login(
            req,
            response,
            auth._LDAPLoginRequest(username="alice", password="private"),
            object(),
        )
    sync.assert_not_awaited()
    assert "set-cookie" not in response.headers


@pytest.mark.asyncio
async def test_ldap_disabled_returns_forbidden_without_starting_a_session():
    req = _request("/auth/ldap/login", "POST")
    req.app.state.server_config = SimpleNamespace(external_auth_type=None)
    response = Response()
    session = AsyncMock()
    with pytest.raises(ForbiddenException):
        await auth.ldap_login(
            req,
            response,
            auth._LDAPLoginRequest(username="test", password="unused"),
            session,
        )
    assert "set-cookie" not in response.headers
    session.commit.assert_not_awaited()
