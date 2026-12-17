from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from gpustack.api import tenant
from gpustack.api.exceptions import ForbiddenException
from gpustack.routes import api_keys
from gpustack.schemas.api_keys import (
    ApiKey,
    ApiKeyCreate,
    ApiKeyListParams,
    ApiKeysPublic,
)
from gpustack.schemas.common import Pagination
from gpustack.schemas.principals import OrgRole
from gpustack.schemas.users import User
from gpustack.server import organization_owner_gate


def _ctx(*, user_id=1, is_admin=False, current_principal_id=10, org_role=None):
    return SimpleNamespace(
        user=User(id=user_id, name=f"user-{user_id}", is_admin=is_admin),
        current_principal_id=current_principal_id,
        org_role=org_role,
    )


class _NoopSession:
    """Stand-in for the session get_api_keys opens via async_session(); the DB
    query itself is monkeypatched, so it only needs the async context manager
    protocol."""

    async def __aenter__(self):
        return object()

    async def __aexit__(self, *exc):
        return False


@pytest.mark.asyncio
async def test_org_owner_lists_all_api_keys_in_current_org(monkeypatch):
    captured = {}

    async def fake_paginated_by_query(**kwargs):
        captured["fields"] = kwargs["fields"]
        return ApiKeysPublic(
            items=[],
            pagination=Pagination(page=1, perPage=100, total=0, totalPage=0),
        )

    monkeypatch.setattr(ApiKey, "paginated_by_query", fake_paginated_by_query)
    monkeypatch.setattr(api_keys, "async_session", lambda: _NoopSession())

    await api_keys.get_api_keys(
        ctx=_ctx(org_role=OrgRole.OWNER),
        params=ApiKeyListParams(),
        user_id=None,
    )

    assert captured["fields"] == {"owner_principal_id": 10}


@pytest.mark.asyncio
async def test_org_member_lists_only_own_api_keys_in_current_org(monkeypatch):
    captured = {}

    async def fake_paginated_by_query(**kwargs):
        captured["fields"] = kwargs["fields"]
        return ApiKeysPublic(
            items=[],
            pagination=Pagination(page=1, perPage=100, total=0, totalPage=0),
        )

    monkeypatch.setattr(ApiKey, "paginated_by_query", fake_paginated_by_query)
    monkeypatch.setattr(api_keys, "async_session", lambda: _NoopSession())

    await api_keys.get_api_keys(
        ctx=_ctx(user_id=2, org_role=OrgRole.MEMBER),
        params=ApiKeyListParams(),
        user_id=None,
    )

    assert captured["fields"] == {"owner_principal_id": 10, "user_id": 2}


@pytest.mark.asyncio
async def test_org_owner_can_delete_other_users_api_key_in_current_org(monkeypatch):
    deleted = {}
    api_key = ApiKey(
        id=5,
        name="team-key",
        user_id=2,
        owner_principal_id=10,
        access_key="access",
        hashed_secret_key="secret",
        created_at=datetime(2026, 1, 1),
        updated_at=datetime(2026, 1, 1),
    )

    monkeypatch.setattr(ApiKey, "one_by_id", AsyncMock(return_value=api_key))

    class FakeAPIKeyService:
        def __init__(self, session):
            self.session = session

        async def delete(self, api_key):
            deleted["api_key_id"] = api_key.id

    monkeypatch.setattr(api_keys, "APIKeyService", FakeAPIKeyService)

    await api_keys.delete_api_key(
        session=object(),
        ctx=_ctx(user_id=1, org_role=OrgRole.OWNER),
        id=5,
    )

    assert deleted["api_key_id"] == 5


@pytest.mark.asyncio
async def test_admin_all_mode_creates_key_with_null_owner(monkeypatch):
    """Admin without an Org context (no X-Organization-Id) creates an
    untenant-pinned key — ``owner_principal_id`` stays NULL so the
    request resolver falls through to user-based resolution on each
    call (admin → None → ``bypass_tenant_filter``), giving the key
    the same cross-principal reach as the admin's cookie session.
    """
    monkeypatch.setattr(ApiKey, "one_by_fields", AsyncMock(return_value=None))

    captured = {}

    async def fake_create(session, api_key):
        captured["owner_principal_id"] = api_key.owner_principal_id
        captured["user_id"] = api_key.user_id
        api_key.id = 1
        api_key.created_at = datetime(2026, 1, 1)
        api_key.updated_at = datetime(2026, 1, 1)
        return api_key

    monkeypatch.setattr(ApiKey, "create", fake_create)

    async with AsyncSession() as session:
        await api_keys.create_api_key(
            session=session,
            ctx=_ctx(user_id=1, is_admin=True, current_principal_id=None),
            key_in=ApiKeyCreate(name="admin-mgmt"),
        )

    assert captured["owner_principal_id"] is None
    assert captured["user_id"] == 1


@pytest.mark.asyncio
async def test_admin_in_org_act_as_lands_key_in_that_org(monkeypatch):
    """Admin with an Org context (X-Organization-Id set, or any non-admin
    caller) still pins the key to the chosen principal — this is the
    explicit ``act-as Org`` flow, not the cross-principal admin reach."""
    monkeypatch.setattr(ApiKey, "one_by_fields", AsyncMock(return_value=None))

    captured = {}

    async def fake_create(session, api_key):
        captured["owner_principal_id"] = api_key.owner_principal_id
        api_key.id = 2
        api_key.created_at = datetime(2026, 1, 1)
        api_key.updated_at = datetime(2026, 1, 1)
        return api_key

    monkeypatch.setattr(ApiKey, "create", fake_create)

    async with AsyncSession() as session:
        await api_keys.create_api_key(
            session=session,
            ctx=_ctx(user_id=1, is_admin=True, current_principal_id=99),
            key_in=ApiKeyCreate(name="acme-mgmt"),
        )

    assert captured["owner_principal_id"] == 99


@pytest.mark.asyncio
async def test_review_org_key_create_checks_revoked_membership_before_lookup_or_insert(
    monkeypatch,
):
    lock = AsyncMock()
    ready = Mock()
    ready.scalar_one.return_value = "read committed"
    active_user = Mock()
    active_user.scalar_one_or_none.return_value = False
    active_org = Mock()
    active_org.scalar_one_or_none.return_value = 10
    read = AsyncMock(side_effect=[ready, active_user, active_org])
    effective_role = AsyncMock(return_value=None)
    lookup = AsyncMock()
    insert = AsyncMock()
    monkeypatch.setattr(organization_owner_gate, "_acquire_review_writer_gate", lock)
    monkeypatch.setattr(tenant, "_resolve_effective_org_role", effective_role)
    monkeypatch.setattr(ApiKey, "one_by_fields", lookup)
    monkeypatch.setattr(ApiKey, "create", insert)

    ctx = _ctx(org_role=OrgRole.MEMBER)
    ctx.is_platform_admin = False
    async with AsyncSession(
        info={organization_owner_gate.OWNER_LIFECYCLE_REVIEW_KEY: True},
    ) as session:
        monkeypatch.setattr(session, "execute", read)
        with pytest.raises(ForbiddenException) as error:
            await api_keys.create_api_key(
                session=session,
                ctx=ctx,
                key_in=ApiKeyCreate(name="revoked-org-fixture"),
            )
        assert error.value.status_code == 403
        assert (
            error.value.message
            == "Organization scope is no longer available for key creation"
        )
        lock.assert_awaited_once_with(session)
        effective_role.assert_awaited_once_with(session, 1, 10)
    assert read.await_count == 3
    lookup.assert_not_awaited()
    insert.assert_not_awaited()


@pytest.mark.parametrize(
    ("sort_by", "expected"),
    [
        (None, [("created_at", "desc"), ("id", "desc")]),
        (",,", [("created_at", "desc"), ("id", "desc")]),
        ("name,-updated_at", [("name", "asc"), ("updated_at", "desc"), ("id", "desc")]),
    ],
)
@pytest.mark.asyncio
async def test_api_key_page_order_uses_a_stable_primary_key_tie_break(
    monkeypatch, sort_by, expected
):
    query = AsyncMock(
        return_value=ApiKeysPublic(
            items=[],
            pagination=Pagination(page=2, perPage=50, total=51, totalPage=2),
        )
    )
    monkeypatch.setattr(ApiKey, "paginated_by_query", query)
    monkeypatch.setattr(api_keys, "async_session", lambda: _NoopSession())

    await api_keys.get_api_keys(
        ctx=_ctx(org_role=OrgRole.OWNER),
        params=ApiKeyListParams(page=2, perPage=50, sort_by=sort_by),
        user_id=None,
    )

    args = query.await_args.kwargs
    assert args["fields"] == {"owner_principal_id": 10}
    assert (args["page"], args["per_page"]) == (2, 50)
    assert args["order_by"] == expected
