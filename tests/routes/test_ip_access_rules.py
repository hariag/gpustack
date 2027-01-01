"""Tests for three-tier inbound IP access control evaluator and API."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from tokenflash.api.auth import get_current_user
from tokenflash.api.tenant import get_tenant_context
from tokenflash.schemas.ip_access_rules import IPAccessRule
from tokenflash.schemas.principals import OrgRole, PrincipalType
from tokenflash.security_ip import (
    build_snapshot,
    check_platform_lockout,
    evaluate_ip_access,
)
from tokenflash.server.deps import get_session
from tokenflash.server.settings.ip_access import IPAccessControlConfig


def _rule(rid, scope_type, rule_type, cidr, scope_id=None, priority=100):
    return IPAccessRule(
        id=rid,
        scope_type=scope_type,
        scope_id=scope_id,
        rule_type=rule_type,
        cidr=cidr,
        priority=priority,
        enabled=True,
    )


def test_ip_evaluator_deny_overrides_allow_and_checks_all_scopes():
    cfg = IPAccessControlConfig(enabled=True, default_action="deny")
    rules = [
        _rule(1, "platform", "allow", "10.0.0.0/8"),
        _rule(2, "platform", "deny", "10.1.0.0/16"),
        _rule(3, "api_key", "allow", "10.2.0.0/16", scope_id=9),
        _rule(4, "model_route", "deny", "10.2.3.4/32", scope_id=5),
    ]
    snap = build_snapshot(cfg, rules)

    assert evaluate_ip_access("10.2.3.5", snap, api_key_id=9, route_id=5).allowed
    assert (
        evaluate_ip_access("10.1.2.3", snap, api_key_id=9, route_id=5).reason
        == "platform_deny"
    )
    assert (
        evaluate_ip_access("10.3.0.1", snap, api_key_id=9).reason
        == "api_key_allowlist_miss"
    )
    assert (
        evaluate_ip_access("10.2.3.4", snap, api_key_id=9, route_id=5).reason
        == "model_route_deny"
    )
    assert evaluate_ip_access("192.0.2.1", snap).reason == "platform_allowlist_miss"


def test_ip_evaluator_supports_ipv6_and_lockout_bypass():
    cfg = IPAccessControlConfig(
        enabled=True,
        default_action="deny",
        lockout_bypass_cidrs=["2001:db8::/32"],
    )
    snap = build_snapshot(cfg, [])
    assert evaluate_ip_access("2001:db8::1", snap).allowed is True
    assert evaluate_ip_access("198.51.100.1", snap).allowed is False


def test_check_platform_lockout_detects_self_block():
    cfg = IPAccessControlConfig(enabled=True, default_action="allow")
    decision = check_platform_lockout(
        "203.0.113.5", cfg, [_rule(1, "platform", "deny", "203.0.113.0/24")]
    )
    assert decision is not None
    assert decision.allowed is False
    assert (
        check_platform_lockout(
            "198.51.100.5", cfg, [_rule(1, "platform", "deny", "203.0.113.0/24")]
        )
        is None
    )


@pytest.mark.parametrize("role", [OrgRole.MEMBER])
def test_ip_access_rules_api_rejects_member(management_app, monkeypatch, role):
    user = SimpleNamespace(id=5, is_admin=False, kind=PrincipalType.USER)
    ctx = SimpleNamespace(
        is_platform_admin=False,
        org_role=role,
        current_principal_id=10,
        user=user,
    )
    monkeypatch.setattr(management_app, "dependency_overrides", {})
    management_app.dependency_overrides[get_current_user] = lambda: user
    management_app.dependency_overrides[get_tenant_context] = lambda: ctx
    management_app.dependency_overrides[get_session] = lambda: SimpleNamespace()

    with TestClient(management_app) as client:
        assert client.get("/v2/ip-access-rules").status_code == 403
        assert (
            client.post("/v2/ip-access-rules/test", json={"ip": "10.0.0.1"}).status_code
            == 403
        )
