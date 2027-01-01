"""Tests for organization summary endpoints, blockers, and membership source."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tokenflash.api.exceptions import ForbiddenException, NotFoundException
from tokenflash.routes import organizations as org_routes
from tokenflash.schemas.organizations import OrganizationSummary
from tokenflash.schemas.principals import OrgRole, Principal, PrincipalType


def _org(org_id=10, name="acme"):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    return Principal(
        id=org_id,
        kind=PrincipalType.ORG,
        name=name,
        display_name=name.title(),
        created_at=now,
        updated_at=now,
    )


def _ctx(*, is_admin=False, principal_id=10, role=OrgRole.OWNER):
    return SimpleNamespace(
        is_platform_admin=is_admin,
        current_principal_id=principal_id,
        org_role=role,
        user=SimpleNamespace(id=1, is_admin=is_admin, kind=PrincipalType.USER),
    )


def test_tenant_resource_models_covers_all_required_tables():
    labels = {label for _, label in org_routes._tenant_resource_models()}
    required = {
        "api_keys",
        "models",
        "model_instances",
        "model_routes",
        "model_files",
        "model_providers",
        "clusters",
        "worker_pools",
        "workers",
        "cloud_credentials",
        "cache_services",
        "custom_recipes",
        "benchmarks",
        "inference_backends",
        "gpu_instances",
        "gpu_instance_persistent_volumes",
        "gpu_instance_persistent_volume_types",
        "gpu_instance_ssh_public_keys",
        "gpu_instance_templates",
    }
    assert required.issubset(labels)


@pytest.mark.asyncio
async def test_resource_blocker_counts_reports_newly_added_tables():
    class FakeResult:
        def __init__(self, value):
            self._value = value

        def one(self):
            return self._value

    async def fake_exec(stmt):
        text = str(stmt)
        if "gpu_instances" in text and "persistent_volume" not in text:
            return FakeResult(3)
        if "workers" in text:
            return FakeResult(2)
        return FakeResult(0)

    session = SimpleNamespace(exec=AsyncMock(side_effect=fake_exec))
    blockers = await org_routes._resource_blocker_counts(session, owner_principal_id=10)
    by_resource = {item["resource"]: item["count"] for item in blockers}
    assert by_resource == {"workers": 2, "gpu_instances": 3}
    names = await org_routes._has_resources(session, owner_principal_id=10)
    assert set(names) == {"workers", "gpu_instances"}


@pytest.mark.asyncio
async def test_get_organization_summary_permissions(monkeypatch):
    org = _org(10, "acme")
    monkeypatch.setattr(org_routes.Principal, "one_by_id", AsyncMock(return_value=org))
    monkeypatch.setattr(
        org_routes,
        "_load_organization_summaries",
        AsyncMock(
            return_value={
                10: OrganizationSummary(
                    member_count=4,
                    group_count=1,
                    cluster_count=2,
                    model_count=3,
                    api_key_count=5,
                )
            }
        ),
    )

    summary = await org_routes.get_organization_summary(
        session=SimpleNamespace(), ctx=_ctx(is_admin=True, principal_id=None), id=10
    )
    assert summary.member_count == 4
    assert summary.api_key_count == 5

    summary_owner = await org_routes.get_organization_summary(
        session=SimpleNamespace(),
        ctx=_ctx(is_admin=False, principal_id=10, role=OrgRole.OWNER),
        id=10,
    )
    assert summary_owner.cluster_count == 2

    with pytest.raises(ForbiddenException):
        await org_routes.get_organization_summary(
            session=SimpleNamespace(),
            ctx=_ctx(is_admin=False, principal_id=10, role=OrgRole.MEMBER),
            id=10,
        )

    with pytest.raises(ForbiddenException):
        await org_routes.get_organization_summary(
            session=SimpleNamespace(),
            ctx=_ctx(is_admin=False, principal_id=99, role=OrgRole.OWNER),
            id=10,
        )

    monkeypatch.setattr(org_routes.Principal, "one_by_id", AsyncMock(return_value=None))
    with pytest.raises(NotFoundException):
        await org_routes.get_organization_summary(
            session=SimpleNamespace(), ctx=_ctx(is_admin=True, principal_id=None), id=10
        )
