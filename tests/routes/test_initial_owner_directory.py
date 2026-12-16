"""Initial organization Owner selection uses a bounded local-account directory."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gpustack.api.exceptions import (
    ForbiddenException,
    InvalidException,
    NotFoundException,
)
from gpustack.routes import organizations
from gpustack.schemas.principals import Principal, PrincipalType


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "enabled,kind,is_admin,exception",
    [
        (False, PrincipalType.USER, True, NotFoundException),
        (True, PrincipalType.USER, False, ForbiddenException),
        (True, PrincipalType.SYSTEM, True, ForbiddenException),
    ],
)
async def test_owner_directory_denies_before_query(enabled, kind, is_admin, exception):
    session = SimpleNamespace(
        info={organizations.OWNER_LIFECYCLE_REVIEW_KEY: enabled}, exec=AsyncMock()
    )
    with pytest.raises(exception):
        await organizations.list_initial_organization_owners(
            session, SimpleNamespace(kind=kind, id=1, is_admin=is_admin)
        )
    session.exec.assert_not_called()


@pytest.mark.asyncio
async def test_owner_directory_returns_minimal_identity_and_literal_search():
    session = SimpleNamespace(
        info={organizations.OWNER_LIFECYCLE_REVIEW_KEY: True},
        exec=AsyncMock(
            side_effect=[
                SimpleNamespace(one=lambda: 3),
                SimpleNamespace(all=lambda: [(42, "case_owner", None)]),
            ]
        ),
    )
    result = await organizations.list_initial_organization_owners(
        session,
        SimpleNamespace(kind=PrincipalType.USER, id=1, is_admin=True),
        page=2,
        perPage=2,
        search="case_owner",
    )
    assert result.model_dump() == {
        "items": [{"id": 42, "username": "case_owner", "full_name": None}],
        "pagination": {"page": 2, "perPage": 2, "total": 3, "totalPage": 2},
    }
    query = session.exec.await_args.args[0]
    assert list(query.selected_columns.keys()) == ["id", "name", "display_name"]
    assert "case/_owner" in query.compile().params.values()
    selection = str(query).lower()
    assert "exists" in selection
    assert "user_passwords.deleted_at is null" in selection
    assert "principals.deleted_at is null" in selection
    assert "principals.is_active is true" in selection
    assert "principals.source" in selection


@pytest.mark.asyncio
async def test_create_revalidates_selected_owner_before_any_write():
    session = SimpleNamespace(
        exec=AsyncMock(return_value=SimpleNamespace(first=lambda: None)),
        add=AsyncMock(),
    )
    with pytest.raises(InvalidException):
        await organizations._create_owned_organization(
            session, Principal(kind=PrincipalType.ORG, name="team-blue"), 42
        )
    query = session.exec.await_args.args[0]
    assert "exists" in str(query).lower()
    assert 42 in query.compile().params.values()
    session.add.assert_not_called()
