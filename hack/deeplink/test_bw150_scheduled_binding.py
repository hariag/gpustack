"""A native binding uses current reserved instance rows, not client GPU indexes."""

from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.server.pd import deeplink_scheduled_binding as binding
from gpustack.api.exceptions import ConflictException
from gpustack.schemas.models import Model, ModelInstance, ModelInstanceStateEnum
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from gpustack.server.pd.deeplink_scheduled_binding import (
    resolve_native_bw150_scheduled_pair,
)
from hack.deeplink import test_bw150_native_launch as native_launch

db = native_launch.db


async def setup(db, monkeypatch):
    profile, artifact, worker, worker_lock, k = await native_launch.current(
        db, monkeypatch
    )
    model = NS(
        id=9,
        deleted_at=None,
        owner_principal_id=4,
        cluster_id=8,
        disaggregation=NS(deeplink_staged_profile=profile),
        replicas=1,
        pd_revision_state=NS(
            execution_id="exec1", target_revision_id=6, running_revision_id=5
        ),
    )
    execution = NS(
        disaggregation=NS(deeplink_staged_profile=profile),
        roles=[NS(name="prefill", replicas=1), NS(name="decode", replicas=1)],
    )
    monkeypatch.setattr(
        binding, "load_pd_execution_model", AsyncMock(return_value=execution)
    )
    worker.system_principal_id = 77
    rows = {
        i: NS(
            id=i,
            model_id=9,
            deleted_at=None,
            owner_principal_id=4,
            cluster_id=8,
            worker_id=73,
            role=role,
            state=ModelInstanceStateEnum.SCHEDULED,
            spans_workers=False,
            distributed_servers=None,
            draining_since=None,
            pd_revision_id=6,
            group_id="9-exec1",
            gpu_indexes=[index],
            computed_resource_claim=NS(vram={index: 1024}),
        )
        for i, role, index in [(12, "prefill", 0), (10, "decode", 1)]
    }
    row_lock = AsyncMock(side_effect=lambda session, i, **kw: rows.get(i))
    monkeypatch.setattr(ModelInstance, "one_by_id", row_lock)
    monkeypatch.setattr(Model, "one_by_id", AsyncMock(return_value=model))
    args = dict(
        model_id=9,
        worker_id=73,
        prefill_instance_id=12,
        decode_instance_id=10,
        reviewed_artifacts=(artifact,),
        minimum_vram_bytes=(1024, 1024),
        expected_worker_system_principal_id=77,
        now=k["now"],
    )
    return model, rows, worker_lock, row_lock, args


@pytest.mark.asyncio
async def test_resolves_only_actual_current_scheduled_pair(db, monkeypatch):
    model, rows, worker_lock, row_lock, args = await setup(db, monkeypatch)
    model.disaggregation = None  # a saved edit must not replace the bound execution
    async with AsyncSession(db) as s:
        proof = await resolve_native_bw150_scheduled_pair(s, **args)
    binding.load_pd_execution_model.assert_awaited_once_with(s, model, 6)
    assert proof.model_id == 9 and proof.revision_id == 6
    assert proof.execution_id == "exec1"
    assert (proof.prefill_instance_id, proof.decode_instance_id) == (12, 10)
    assert proof.pair.prefill.device.gpu_index == 0
    assert proof.pair.decode.device.gpu_index == 1
    assert [c.args[1] for c in row_lock.await_args_list] == [10, 12]
    assert all(
        c.kwargs == {"for_update": True, "refresh": True}
        for c in row_lock.await_args_list
    )
    assert worker_lock.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        "same-member",
        "missing-member",
        "wrong-model",
        "wrong-role",
        "wrong-worker",
        "wrong-owner",
        "wrong-cluster",
        "pending",
        "stopped",
        "draining",
        "old-revision",
        "wrong-group",
        "multi-gpu",
        "no-claim",
        "wrong-claim",
        "underclaim",
        "overclaim",
        "same-card",
        "distributed",
        "legacy-stop",
        "existing-workload",
        "missing-profile",
        "missing-revision",
        "no-minimum",
        "multi-prefill",
        "worker-principal-changed",
    ],
)
async def test_invalid_current_reservations_fail_closed(db, monkeypatch, failure):
    model, rows, worker_lock, _, args = await setup(db, monkeypatch)
    row = rows[12]

    def same_card():
        rows[10].gpu_indexes = [0]
        rows[10].computed_resource_claim.vram = {0: 1024}

    mutations = {
        "same-member": lambda: args.update(decode_instance_id=12),
        "missing-member": lambda: args.update(decode_instance_id=99),
        "wrong-model": lambda: setattr(row, "model_id", 7),
        "wrong-role": lambda: setattr(row, "role", "decode"),
        "wrong-worker": lambda: setattr(row, "worker_id", 999),
        "wrong-owner": lambda: setattr(row, "owner_principal_id", 99),
        "wrong-cluster": lambda: setattr(row, "cluster_id", 99),
        "pending": lambda: setattr(row, "state", ModelInstanceStateEnum.PENDING),
        "stopped": lambda: setattr(model, "replicas", 0),
        "draining": lambda: setattr(row, "draining_since", args["now"]),
        "old-revision": lambda: setattr(row, "pd_revision_id", 5),
        "wrong-group": lambda: setattr(row, "group_id", "9-exec0"),
        "multi-gpu": lambda: setattr(row, "gpu_indexes", [0, 1]),
        "no-claim": lambda: setattr(row, "computed_resource_claim", None),
        "wrong-claim": lambda: setattr(row.computed_resource_claim, "vram", {1: 1024}),
        "underclaim": lambda: setattr(row.computed_resource_claim, "vram", {0: 1023}),
        "overclaim": lambda: setattr(row.computed_resource_claim, "vram", {0: 1 << 60}),
        "same-card": same_card,
        "distributed": lambda: setattr(row, "spans_workers", True),
        "legacy-stop": lambda: setattr(
            row, "distributed_servers", NS(legacy_stop=object(), workloads=None)
        ),
        "existing-workload": lambda: setattr(
            row,
            "distributed_servers",
            NS(orchestration_mode="managed", workloads=[object()]),
        ),
        "missing-profile": lambda: setattr(
            binding.load_pd_execution_model.return_value, "disaggregation", None
        ),
        "missing-revision": lambda: setattr(
            binding.load_pd_execution_model,
            "side_effect",
            ConflictException(message="missing"),
        ),
        "no-minimum": lambda: args.update(minimum_vram_bytes=(0, 1024)),
        "multi-prefill": lambda: setattr(
            binding.load_pd_execution_model.return_value.roles[0], "replicas", 2
        ),
        "worker-principal-changed": lambda: setattr(
            worker_lock.return_value, "system_principal_id", 88
        ),
    }
    mutations[failure]()
    async with AsyncSession(db) as s:
        with pytest.raises(DeepLinkArtifactMismatch):
            await resolve_native_bw150_scheduled_pair(s, **args)
