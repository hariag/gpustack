"""Role, workspace and actor isolation for the quota and rate-limit tabs."""

from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from tokenflash.api.exceptions import ForbiddenException
from tokenflash.routes.governance_scope import (
    ensure_writable,
    policy_owner,
    policy_scope,
    validate_subject,
)
from tokenflash.schemas.principals import OrgRole, PrincipalType
from tokenflash.schemas.quotas import QuotaScopeEnum
from tokenflash.server import quota_service, rate_limit_service


def _ctx(owner=13, admin=False, role=OrgRole.OWNER):
    return NS(
        current_principal_id=owner,
        is_platform_admin=admin,
        org_role=role,
        user=NS(id=7, kind=PrincipalType.USER),
    )


def _policy(kind=QuotaScopeEnum.ORGANIZATION, owner=13):
    return NS(
        scope_type=kind, scope_id=owner, owner_principal_id=owner, model_route_id=0
    )


def test_selected_admin_can_manage_only_selected_organization():
    admin = _ctx(admin=True)
    assert policy_scope(admin) == 13
    assert policy_owner(admin, _policy()) == 13
    ensure_writable(admin, _policy())
    with pytest.raises(ForbiddenException):
        policy_owner(admin, _policy(owner=14))
    with pytest.raises(ForbiddenException):
        ensure_writable(admin, _policy(owner=14))
    assert policy_scope(_ctx(None, True)) is None


def test_parent_ceiling_is_read_only_for_owner_and_cannot_be_reset():
    ctx = _ctx()
    assert policy_scope(ctx) == 13
    with pytest.raises(ForbiddenException):
        ensure_writable(ctx, _policy())
    with pytest.raises(ForbiddenException):
        policy_owner(ctx, _policy())
    ensure_writable(ctx, _policy(QuotaScopeEnum.USER))
    with pytest.raises(ForbiddenException):
        ensure_writable(ctx, _policy(QuotaScopeEnum.USER, owner=3))
    with pytest.raises(ForbiddenException):
        policy_scope(_ctx(role=OrgRole.MEMBER))


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", [QuotaScopeEnum.API_KEY, QuotaScopeEnum.MODEL_ROUTE])
async def test_owner_cannot_bind_other_organizations_resources(kind):
    session = NS(get=AsyncMock(return_value=NS(owner_principal_id=81, deleted_at=None)))
    with pytest.raises(ForbiddenException):
        await validate_subject(session, _ctx(), _policy(kind), 13)


@pytest.mark.asyncio
async def test_same_user_in_another_org_does_not_consume_this_organizations_quota(
    monkeypatch,
):
    item = NS(
        owner_principal_id=13,
        scope_type="user",
        scope_id=7,
        model_route_id=0,
        resource_type="tokens",
    )
    snap = NS(has_active_policies=True, entries=[item])
    monkeypatch.setattr(quota_service, "get_cached_quota_snapshot_sync", lambda: snap)
    assert quota_service.check_token_quota_sync(
        org_id=14, user_id=7, estimated_tokens=8
    ).allowed
    session = NS(exec=AsyncMock(return_value=NS(all=lambda: [item])))
    assert (
        await quota_service.record_token_usage_for_quotas(
            session, org_id=14, user_id=7, tokens=15
        )
        == 0
    )

    def matched(owner):
        return rate_limit_service._match_policies(
            snap, org_id=owner, user_id=7, api_key_id=None, model_route_id=None
        )

    assert matched(14) == []
    assert matched(13) == [item]
    item.owner_principal_id = None
    assert matched(14) == [item]
