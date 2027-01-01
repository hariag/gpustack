"""Tests for GET /v2/capabilities."""

from types import SimpleNamespace

from fastapi.testclient import TestClient

from tokenflash.api.auth import get_current_user
from tokenflash.schemas.principals import PrincipalType


def test_capabilities_returns_safe_flags(management_app, monkeypatch):
    app = management_app
    user = SimpleNamespace(id=1, is_admin=False, kind=PrincipalType.USER)
    monkeypatch.setattr(app, "dependency_overrides", {})
    app.dependency_overrides[get_current_user] = lambda: user
    app.state.server_config = SimpleNamespace(
        gateway_mode="disabled",
        redis_url="redis://secret-host:6379/0",
    )
    app.state.coordinator = None

    with TestClient(app) as client:
        resp = client.get("/v2/capabilities")

    assert resp.status_code == 200
    body = resp.json()
    assert body["multi_tenancy"] is True
    assert body["white_label"] is True
    assert body["ldap"] is True
    assert body["management_audit"] is True
    assert body["ip_access_control"] is True
    assert body["quotas"] is True
    assert body["rate_limits"] is True
    assert body["alerts"] is True
    assert body["billing"] is True
    assert body["resource_topology"] is True
    assert body["gateway_mode"] == "disabled"
    assert body["redis_enabled"] is True
    assert body["coordinator"] == "local"
    assert "secret-host" not in resp.text
