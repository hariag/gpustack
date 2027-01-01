"""Tests for management audit log redaction, hash-chain sealing, and RBAC."""

from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from tokenflash.api.auth import get_current_user
from tokenflash.api.management_audit import (
    redact_payload,
    seal_pending_audit_logs,
    verify_audit_chain,
)
from tokenflash.api.tenant import get_tenant_context
from tokenflash.schemas.management_audit import ManagementAuditLog
from tokenflash.schemas.principals import OrgRole, PrincipalType
from tokenflash.server.deps import get_session


def test_redact_payload_masks_nested_secrets():
    raw = {
        "username": "alice",
        "password": "secret-value",
        "nested": {
            "oidc_client_secret": "shh",
            "Authorization": "Bearer abc",
            "ok": True,
        },
        "items": [{"api_key": "k1", "label": "visible"}],
    }
    cleaned = redact_payload(raw)
    assert cleaned["username"] == "alice"
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["nested"]["oidc_client_secret"] == "[REDACTED]"
    assert cleaned["nested"]["Authorization"] == "[REDACTED]"
    assert cleaned["nested"]["ok"] is True
    assert cleaned["items"][0]["api_key"] == "[REDACTED]"
    assert cleaned["items"][0]["label"] == "visible"


@pytest.mark.asyncio
async def test_hash_chain_seal_and_tamper_detection():
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = [
        ManagementAuditLog(
            id=1,
            created_at=now,
            action="model.create",
            category="model",
            http_method="POST",
            request_path="/v2/models",
            status_code=200,
            result="success",
        ),
        ManagementAuditLog(
            id=2,
            created_at=now,
            action="api_key.create",
            category="iam",
            http_method="POST",
            request_path="/v2/api-keys",
            status_code=200,
            result="success",
        ),
    ]

    class FakeSession:
        def __init__(self):
            self._call = 0

        async def exec(self, stmt):
            text = str(stmt)
            if "IS NOT NULL" in text:
                sealed = [r for r in rows if r.entry_hash is not None]
                return SimpleNamespace(first=lambda: sealed[-1] if sealed else None)
            if "IS NULL" in text:
                unsealed = [r for r in rows if r.entry_hash is None]
                return SimpleNamespace(all=lambda: unsealed)
            return SimpleNamespace(all=lambda: rows)

        def add(self, _obj):
            return None

        async def commit(self):
            return None

    session = FakeSession()
    sealed_count = await seal_pending_audit_logs(session)
    assert sealed_count == 2
    assert rows[0].entry_hash is not None
    assert rows[1].prev_hash == rows[0].entry_hash

    ok = await verify_audit_chain(session)
    assert ok == {"valid": True, "checked": 2, "unsealed": 0, "first_broken_id": None}

    # Tamper with row 2 and verify failure points at id=2
    rows[1].action = "tampered.action"
    bad = await verify_audit_chain(session)
    assert bad["valid"] is False
    assert bad["first_broken_id"] == 2


def test_management_audit_denies_regular_member(management_app, monkeypatch):
    member = SimpleNamespace(id=5, is_admin=False, kind=PrincipalType.USER)
    ctx = SimpleNamespace(
        is_platform_admin=False,
        org_role=OrgRole.MEMBER,
        current_principal_id=10,
        user=member,
    )
    monkeypatch.setattr(management_app, "dependency_overrides", {})
    management_app.dependency_overrides[get_current_user] = lambda: member
    management_app.dependency_overrides[get_tenant_context] = lambda: ctx
    management_app.dependency_overrides[get_session] = lambda: SimpleNamespace()

    with TestClient(management_app) as client:
        assert client.get("/v2/audit/management").status_code == 403
        assert client.get("/v2/audit/management/verify").status_code == 403
