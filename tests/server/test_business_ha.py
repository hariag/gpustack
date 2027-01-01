"""Unit tests for Stage 7.3 business-plane HA policies."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from tokenflash.scheduler.scheduler import apply_placement_spread_policy
from tokenflash.schemas.models import (
    FailoverPolicyConfig,
    InferenceHealthCheckConfig,
    PlacementConfig,
    PlacementSpreadModeEnum,
)
from tokenflash.schemas.workers import WorkerStateEnum
from tokenflash.server.worker_instance_cleaner import WorkerInstanceCleaner
from tokenflash.worker.serve_manager import _get_inference_health_check_config


def test_apply_placement_spread_policy():
    w1 = SimpleNamespace(id=1, labels={"zone": "az-a"})
    w2 = SimpleNamespace(id=2, labels={"zone": "az-a"})
    w3 = SimpleNamespace(id=3, labels={"zone": "az-b"})
    existing = [SimpleNamespace(model_id=10, worker_id=1)]

    def _cands():
        return [
            SimpleNamespace(worker=w1, score=100.0),
            SimpleNamespace(worker=w2, score=100.0),
            SimpleNamespace(worker=w3, score=100.0),
        ]

    # none / unset -> no-op
    m_none = SimpleNamespace(id=10, placement=None)
    assert len(apply_placement_spread_policy(m_none, _cands(), existing)) == 3

    # require by worker -> drops w1 only
    m_req_w = SimpleNamespace(
        id=10,
        placement=PlacementConfig(spread=PlacementSpreadModeEnum.REQUIRE),
    )
    out = apply_placement_spread_policy(m_req_w, _cands(), existing)
    assert [c.worker.id for c in out] == [2, 3]

    # require by topology_key=zone -> drops both az-a workers
    m_req_z = SimpleNamespace(
        id=10,
        placement=PlacementConfig(
            spread=PlacementSpreadModeEnum.REQUIRE, topology_key="zone"
        ),
    )
    out_z = apply_placement_spread_policy(m_req_z, _cands(), existing)
    assert [c.worker.id for c in out_z] == [3]

    # prefer by topology_key=zone -> penalizes az-a workers by 50
    m_pref_z = SimpleNamespace(
        id=10,
        placement=PlacementConfig(
            spread=PlacementSpreadModeEnum.PREFER, topology_key="zone"
        ),
    )
    out_p = apply_placement_spread_policy(m_pref_z, _cands(), existing)
    assert [c.score for c in out_p] == [50.0, 50.0, 100.0]


def test_inference_health_check_prefers_structured_config_with_env_fallback():
    model_structured = SimpleNamespace(
        inference_health_check=InferenceHealthCheckConfig(
            enabled=True,
            interval_seconds=45,
            timeout_seconds=12,
            failure_threshold=5,
            path="/ready",
        ),
        env={
            "TOKENFLASH_MODEL_INFERENCE_HEALTH_CHECK_ENABLED": "false",
            "TOKENFLASH_MODEL_INFERENCE_HEALTH_CHECK_INTERVAL": "999",
        },
        backend="vllm",
        disaggregation=None,
    )
    cfg = _get_inference_health_check_config(model_structured)
    assert cfg == {
        "enabled": True,
        "interval": 45,
        "timeout": 12,
        "threshold": 5,
        "path": "/ready",
    }

    model_env = SimpleNamespace(
        inference_health_check=None,
        env={
            "TOKENFLASH_MODEL_INFERENCE_HEALTH_CHECK_ENABLED": "true",
            "TOKENFLASH_MODEL_INFERENCE_HEALTH_CHECK_INTERVAL": "60",
            "TOKENFLASH_MODEL_INFERENCE_HEALTH_CHECK_TIMEOUT": "20",
            "TOKENFLASH_MODEL_INFERENCE_HEALTH_CHECK_FAILURE_THRESHOLD": "2",
        },
        backend="vllm",
        disaggregation=None,
    )
    with patch(
        "tokenflash.worker.serve_manager.require_backend_family", return_value="vllm"
    ):
        cfg_env = _get_inference_health_check_config(model_env)
    assert cfg_env["enabled"] is True
    assert cfg_env["interval"] == 60
    assert cfg_env["timeout"] == 20
    assert cfg_env["threshold"] == 2


@pytest.mark.asyncio
async def test_worker_instance_cleaner_respects_migrate_managed_workloads():
    offline_worker = SimpleNamespace(
        id=9,
        name="node-offline",
        cluster_id=1,
        state=WorkerStateEnum.NOT_READY,
        heartbeat_time=None,
        maintenance=None,
    )
    inst_keep = SimpleNamespace(
        id=1, name="managed-keep", model_id=101, worker_id=9, cluster_id=1
    )
    inst_migrate = SimpleNamespace(
        id=2, name="managed-migrate", model_id=102, worker_id=9, cluster_id=1
    )
    models = [
        SimpleNamespace(id=101, failover_policy=None),
        SimpleNamespace(
            id=102,
            failover_policy=FailoverPolicyConfig(migrate_managed_workloads=True),
        ),
    ]
    batch_delete = AsyncMock()

    class _FakeSessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return False

    with (
        patch(
            "tokenflash.server.worker_instance_cleaner.async_session",
            return_value=_FakeSessionCtx(),
        ),
        patch(
            "tokenflash.server.worker_instance_cleaner.Worker.all_by_fields",
            new=AsyncMock(return_value=[offline_worker]),
        ),
        patch(
            "tokenflash.server.worker_instance_cleaner.is_heartbeat_offline",
            return_value=(True, "2026-12-31T00:00:00Z"),
        ),
        patch(
            "tokenflash.server.worker_instance_cleaner.ModelInstance.all_by_fields",
            new=AsyncMock(return_value=[inst_keep, inst_migrate]),
        ),
        patch(
            "tokenflash.server.worker_instance_cleaner.has_model_instance_stop_barrier",
            return_value=True,
        ),
        patch(
            "tokenflash.server.worker_instance_cleaner.Model.all_by_ids",
            new=AsyncMock(return_value=models),
        ),
        patch(
            "tokenflash.server.worker_instance_cleaner.get_model_instance_worker_match",
            return_value=SimpleNamespace(matched=True),
        ),
        patch(
            "tokenflash.server.worker_instance_cleaner.ModelInstanceService"
        ) as svc_cls,
    ):
        svc_cls.return_value.batch_delete = batch_delete
        await WorkerInstanceCleaner()._cleanup_offline_worker_instances()

    batch_delete.assert_awaited_once()
    deleted = batch_delete.call_args[0][0]
    assert [d.id for d in deleted] == [2]
