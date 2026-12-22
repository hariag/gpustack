"""Review API contracts; no Worker or accelerator belongs in these tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from starlette.requests import Request

from gpustack.api.exceptions import ForbiddenException, NotFoundException
from gpustack.routes.organization_gpu_quotas import (
    GPUQuotaUpdate,
    GPUQuotaView,
    _authorize,
)
from gpustack.schemas.principals import PrincipalType
from gpustack.server.organization_gpu_footprint import MAX_BYTES
from gpustack.server.organization_gpu_quota_snapshot import read_gpu_policy_snapshot


@pytest.mark.parametrize(
    "update",
    [
        {"expected_revision": 0, "limit_bytes": "1"},
        {"expected_revision": "0", "limit_bytes": True},
        {"expected_revision": "00", "limit_bytes": "1"},
        {"expected_revision": "0", "limit_bytes": "1e3"},
        {"expected_revision": "0", "limit_bytes": str(MAX_BYTES + 1)},
        {"expected_revision": "0", "limit_bytes": "1\n"},
        {"expected_revision": "0", "limit_bytes": "", "cluster_id": 1},
        {"expected_revision": "0", "limit_bytes": "1", "enforcement_active": True},
    ],
)
def test_reject_coercion_and_unreviewed_fields(update):
    with pytest.raises(ValidationError):
        GPUQuotaUpdate.model_validate(update)


def test_exact_wire_bytes_and_zero():
    assert GPUQuotaUpdate(
        expected_revision="0", limit_bytes=str(MAX_BYTES)
    ).limit_bytes == str(MAX_BYTES)
    assert GPUQuotaUpdate(expected_revision="1", limit_bytes="0").limit_bytes == "0"


async def snapshot(row):
    result = SimpleNamespace(one=lambda: row)
    session = SimpleNamespace(execute=AsyncMock(return_value=result))
    value = await read_gpu_policy_snapshot(session, org_id=7)
    assert session.execute.await_count == 1
    statement = str(
        session.execute.await_args.args[0].compile(dialect=postgresql.dialect())
    )
    assert (
        "org_gpu_quota_policy" in statement
        and "stop_confirmed_at IS NOT NULL" in statement
    )
    return GPUQuotaView.model_validate(value)


@pytest.mark.asyncio
async def test_unconfigured_distinct_from_zero_and_independent_of_enforcement():
    empty = await snapshot((None, None, 0, 0, 0))
    assert empty.revision == "0" and empty.limit_bytes is None
    assert (
        empty.unreleased_reserved_bytes is None and empty.policy_headroom_bytes is None
    )
    current = await snapshot((0, 2, 420, 300, 0))
    assert current.mode == "review-policy-only" and not current.enforcement_active
    assert current.limit_bytes == current.policy_headroom_bytes == "0"
    assert current.unreleased_reserved_bytes == "420"
    assert current.stop_observed_unreleased_bytes == "300"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "row",
    [
        (None, None, 2, 0, 0),
        (5, 1, 6, 0, 1),
        (5, 1, 2, 3, 0),
        (5, 1, MAX_BYTES + 1, 0, 0),
    ],
)
async def test_reconciliation_rejects_unmanaged_unknown_or_invalid_held_bytes(row):
    with pytest.raises(ValueError):
        await snapshot(row)


def request(values, *, api_key=False, session=True):
    r = Request(
        {
            "type": "http",
            "headers": [
                *[(b"x-organization-id", v) for v in values],
                *([(b"cookie", b"gpustack_session=fixture")] if session else []),
            ],
        }
    )
    if api_key:
        r.state.api_key = object()
    return r


@pytest.mark.asyncio
async def test_missing_duplicate_scope_api_key_and_sqlite_fail_before_data_access():
    user = SimpleNamespace(kind=PrincipalType.USER, id=12)
    ctx = SimpleNamespace(user=user, current_principal_id=7)
    session = SimpleNamespace(
        get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql")),
        exec=AsyncMock(),
    )
    for rejected in (
        request([]),
        request([b"7", b"7"]),
        request([b"8"]),
        request([b"07"]),
        request([b"7"], api_key=True),
        request([b"7"], session=False),
    ):
        with pytest.raises(ForbiddenException):
            await _authorize(rejected, session, ctx, 7, write=True)
    session.exec.assert_not_awaited()
    sqlite = SimpleNamespace(
        get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))
    )
    with pytest.raises(NotFoundException):
        await _authorize(request([b"7"]), sqlite, ctx, 7)
