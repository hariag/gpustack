"""Verify live quota inventory, summaries and admission use one resource definition."""

from types import SimpleNamespace as NS

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.routes.quotas import get_quota_status, list_quotas
from tokenflash.schemas.gpu_instances import (
    GPUInstance,
    GPUInstanceEphemeralVolume,
    GPUInstanceSpec,
    GPUInstanceStatus,
    GPUInstanceVolume,
)
from tokenflash.schemas.models import (
    ComputedResourceClaim,
    Model,
    ModelInstance,
    ModelInstanceStateEnum,
)
from tokenflash.schemas.quotas import QuotaPolicy, QuotaUsageCounter
from tokenflash.server.quota_service import (
    _model_allocation,
    count_active_org_gpu_instances,
    count_active_org_model_gpus,
    current_period_key,
)


def test_distributed_model_sums_subordinates_once():
    assert _model_allocation(
        [0],
        NS(vram={0: 33}),
        NS(
            subordinate_workers=[
                NS(gpu_indexes=[2, 3], computed_resource_claim=NS(vram={2: 9, 3: 1}))
            ]
        ),
    ) == (3, 43)
    assert _model_allocation([], NS(non_model_workload=True), None) == (0, 0)


@pytest.mark.asyncio
async def test_live_inventory_and_period_usage_agree_across_pages():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            for cls in (
                Model,
                ModelInstance,
                GPUInstance,
                QuotaPolicy,
                QuotaUsageCounter,
            ):
                await conn.run_sync(cls.__table__.create, checkfirst=True)
        factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            ctx = NS(user=NS(id=4), current_principal_id=10, is_platform_admin=True)
            for i, org, replicas in [(1, 10, 1), (2, 10, 2), (3, 11, 8), (4, 10, 0)]:
                session.add(
                    Model(
                        id=i,
                        name=f"model-{i}",
                        owner_principal_id=org,
                        replicas=replicas,
                        source="huggingface",
                        huggingface_repo_id=f"org/m{i}",
                    )
                )
            session.add(
                ModelInstance(
                    name="example",
                    model_id=1,
                    model_name="model-1",
                    owner_principal_id=10,
                    gpu_indexes=[0, 1],
                    state=ModelInstanceStateEnum.RUNNING,
                    computed_resource_claim=ComputedResourceClaim(
                        vram={0: 1048575, 1: 1048577}
                    ),
                    source="huggingface",
                    huggingface_repo_id="org/m1",
                )
            )
            spec = GPUInstanceSpec(
                type_="gpu",
                image="busybox",
                volume=GPUInstanceVolume(ephemeral=GPUInstanceEphemeralVolume()),
            )
            for i, (org, phase) in enumerate(
                [(10, None), (10, "Ready"), (10, "Deleting"), (11, "Ready")]
            ):
                session.add(
                    GPUInstance(
                        owner_principal_id=org,
                        cluster_id=1,
                        name=f"test-{i}",
                        spec=spec,
                        status=GPUInstanceStatus(phase=phase) if phase else None,
                    )
                )
            for i, resource in enumerate(
                ["gpu_count", "gpu_instances", "gpu_memory_mib", "tokens"], 1
            ):
                period = "monthly" if i == 4 else "concurrent"
                session.add(
                    QuotaPolicy(
                        id=i,
                        scope_type="organization",
                        scope_id=10,
                        owner_principal_id=10,
                        resource_type=resource,
                        period=period,
                        limit_value=3,
                        action="alert_only",
                        warn_threshold_pct=60,
                        critical_threshold_pct=90,
                    )
                )
                session.add(
                    QuotaUsageCounter(
                        policy_id=i,
                        period_key=current_period_key(period),
                        used_value=1 if i == 4 else 99,
                        reserved_value=1,
                    )
                )
            session.add(
                QuotaPolicy(
                    scope_type="organization",
                    scope_id=11,
                    owner_principal_id=11,
                    resource_type="gpu_count",
                    period="concurrent",
                    limit_value=20,
                )
            )
            await session.commit()
            assert await count_active_org_gpu_instances(session, 10) == 2
            assert await count_active_org_model_gpus(session, 10) == 4
            assert await count_active_org_model_gpus(session, 11) == 8
            summary = await get_quota_status(session, ctx)
            pages = [await list_quotas(session, ctx, page=n, perPage=2) for n in (1, 2)]
            assert all(
                p.pagination.total == 4 and p.pagination.totalPage == 2 for p in pages
            )
            rows = {q.id: q for p in pages for q in p.items}
            assert set(rows) == {q.policy_id for q in summary.items} == {1, 2, 3, 4}
            for item in summary.items:
                row = rows[item.policy_id]
                assert (
                    row.used_value
                    == item.used_value
                    == {1: 4, 2: 2, 3: 2, 4: 1}[row.id]
                )
                assert row.reserved_value == item.reserved_value == int(row.id == 4)
                assert row.remaining_value == item.remaining_value == int(row.id != 1)
                assert row.utilization_pct == item.utilization_pct
            assert rows[1].utilization_pct == 133.33
            assert rows[3].enforcement_mode == "monitor_only"
    finally:
        await engine.dispose()
