from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tokenflash.api.exceptions import ForbiddenException
from tokenflash.monitoring import host
from tokenflash.routes import resource_monitoring
from tokenflash.schemas.principals import PrincipalType, OrgRole


def row(**kw):
    labels = dict(
        __name__="ALERTS",
        worker_id="4",
        cluster_id="7",
        alertname="TokenFlashNetworkDrops",
        resource="network",
        severity="warning",
        device="ens4",
        alertstate="firing",
        instance="hidden",
    )
    labels.update(kw)
    return {"metric": labels, "value": [100, "1"]}


@pytest.mark.asyncio
async def test_alarm_only_includes_owned_worker_and_cluster_pairs(monkeypatch):
    stub = AsyncMock(
        return_value=[
            row(),
            row(),
            row(worker_id="1"),
            row(cluster_id="8"),
            row(alertstate="pending"),
            row(alertname="Other"),
            row(resource="storage"),
            row(__name__="up", job=host._NODE),
            row(
                alertname="TokenFlashStorageReadOnly",
                resource="storage",
                severity="critical",
                mountpoint="/data",
            ),
        ]
    )
    monkeypatch.setattr(host, "query_instant", stub)
    monkeypatch.setattr(host, "prometheus_url", lambda: "http://test")
    r = await host.collect_active_host_alerts([(4, "node", 7)], object())
    assert r.status == "online" and r.total == 2
    assert [item.item for item in r.items] == ["/data", "ens4"]
    assert "hidden" not in r.model_dump_json()
    assert 'worker_id=~"4"' in stub.await_args.args[2]
    assert (await host.collect_active_host_alerts([], object())).status == "empty"
    stub.assert_awaited_once()
    stub.side_effect = TimeoutError()
    assert (
        await host.collect_active_host_alerts([(4, "node", 7)], object())
    ).status == "unavailable"


@pytest.mark.asyncio
async def test_summary_cannot_cross_tenants_or_use_a_cluster_grant(monkeypatch):
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    ctx = SimpleNamespace(
        user=SimpleNamespace(kind=PrincipalType.USER),
        org_role=OrgRole.OWNER,
        current_principal_id=10,
        is_platform_admin=False,
        accessible_cluster_ids={900},
    )
    s = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(all=lambda: [])))
    await resource_monitoring.get_active_host_alerts(request, s, ctx)
    stmt = str(
        s.exec.await_args.args[0].compile(compile_kwargs={"literal_binds": True})
    )
    assert "owner_principal_id = 10" in stmt and "900" not in stmt
    ctx.org_role = OrgRole.MEMBER
    with pytest.raises(ForbiddenException):
        await resource_monitoring.get_active_host_alerts(request, s, ctx)
    ctx.is_platform_admin = True
    ctx.user.kind = PrincipalType.SYSTEM
    with pytest.raises(ForbiddenException):
        await resource_monitoring.get_active_host_alerts(request, s, ctx)
    s.exec.assert_awaited_once()
