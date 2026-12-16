from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from gpustack.api import tenant
from gpustack.api.exceptions import ForbiddenException, ServiceUnavailableException
from gpustack.schemas.principals import OrgRole, PrincipalType
from gpustack.server import organization_owner_gate as gate


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "enabled,kind,org_id",
    [
        (False, PrincipalType.USER, 10),
        (True, PrincipalType.USER, None),
        (True, PrincipalType.USER, 7),
        (True, PrincipalType.SYSTEM, 10),
    ],
)
async def test_unaffected_key_creation_flows(monkeypatch, enabled, kind, org_id):
    lock = AsyncMock()
    monkeypatch.setattr(gate, "_acquire_review_writer_gate", lock)
    session = SimpleNamespace(info={gate.OWNER_LIFECYCLE_REVIEW_KEY: enabled})
    ctx = SimpleNamespace(
        user=SimpleNamespace(id=7, kind=kind), current_principal_id=org_id
    )
    await gate.prepare_organization_key_creation(session, ctx)
    lock.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "isolation,actor_admin,org,was_admin,prior_role,current_role,expected",
    [
        ("read committed", False, 10, False, OrgRole.MEMBER, OrgRole.MEMBER, None),
        ("read committed", False, 10, False, OrgRole.OWNER, OrgRole.MEMBER, None),
        ("read committed", False, 10, False, OrgRole.MEMBER, None, ForbiddenException),
        ("read committed", None, 10, False, OrgRole.OWNER, None, ForbiddenException),
        ("read committed", False, None, False, OrgRole.MEMBER, None, ForbiddenException),
        ("read committed", True, 10, True, None, None, None),
        ("read committed", False, 10, True, None, None, ForbiddenException),
        ("read committed", True, 10, False, None, OrgRole.MEMBER, ForbiddenException),
        ("repeatable read", False, 10, False, OrgRole.MEMBER, None,
         ServiceUnavailableException),
    ],
)
async def test_guard_rechecks_fresh_organization_authority(
    monkeypatch, isolation, actor_admin, org, was_admin, prior_role, current_role, expected
):
    events = []

    async def lock(session):
        events.append("lock")

    values = iter((isolation, actor_admin, org))

    async def execute(statement):
        events.append("read")
        return Mock(
            scalar_one=lambda: next(values), scalar_one_or_none=lambda: next(values)
        )

    async def resolve(session, actor_id, org_id):
        assert (actor_id, org_id) == (7, 10)
        events.append("resolve")
        return current_role

    monkeypatch.setattr(gate, "_acquire_review_writer_gate", lock)
    monkeypatch.setattr(tenant, "_resolve_effective_org_role", resolve)
    session = SimpleNamespace(
        info={gate.OWNER_LIFECYCLE_REVIEW_KEY: True},
        execute=execute,
    )
    ctx = SimpleNamespace(
        user=SimpleNamespace(id=7, kind=PrincipalType.USER),
        current_principal_id=10,
        is_platform_admin=was_admin,
        org_role=prior_role,
    )
    if expected is None:
        await gate.prepare_organization_key_creation(session, ctx)
    else:
        with pytest.raises(expected):
            await gate.prepare_organization_key_creation(session, ctx)
    assert events[:2] == ["lock", "read"]
    if isolation != "read committed" or actor_admin is None or org is None:
        assert "resolve" not in events
