"""Staged reservation proof is private, exact, and blocked from public admission."""

import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.exceptions import BadRequestException, ConflictException
from gpustack.schemas.models import ModelCreate, ModelInstanceStateEnum
from gpustack.schemas.pd_mode_resolution import PDDeploymentResolveRequest
from gpustack.server.pd import deeplink_scheduled_binding as binding
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    review_role_artifacts,
)
from gpustack.server.pd.mode_resolver import (
    resolve_pd_deployment,
    resolution_can_commit,
)
from gpustack.validation.pd import validate_pd_config
from hack.deeplink.test_bw150_local_pd import local_spec
from hack.deeplink.test_bw150_native_review import NOW
from hack.deeplink import test_bw150_scheduled_binding as scheduled_binding
from hack.deeplink.test_bw150_staged_review_contract import staged_fixture

db = scheduled_binding.db


def staged_spec():
    spec = local_spec()
    spec["disaggregation"]["mode"] = "custom"
    spec["disaggregation"]["deeplink_staged_profile"].update(
        profile="deeplink-bw150-local-staged-lab", transport="dlslime-staged-host"
    )
    return spec


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options",
    [
        {},
        {"plan_verified": True},
        {"for_evaluation": True},
        {"skip_runtime_availability": True},
    ],
)
async def test_staged_public_admission_remains_closed(options):
    spec = ModelCreate.model_validate(dict(staged_spec(), replicas=0))
    with pytest.raises(BadRequestException) as error:
        await validate_pd_config(None, spec, **options)
    assert "not available for public deployment" in error.value.message


def test_staged_draft_and_generic_artifact_are_rejected():
    request = PDDeploymentResolveRequest.model_validate({"deployment": staged_spec()})
    result = resolve_pd_deployment(request.deployment, {"hygon"}, {}, {})
    assert result.status == "mismatch" and not resolution_can_commit(result)
    assert result.plan is None and result.preview_token is None
    assert result.reasons[0].code == "deeplink_staged_unverified"
    with pytest.raises(DeepLinkArtifactMismatch, match="dedicated local review"):
        review_role_artifacts(
            request.deployment.disaggregation.deeplink_staged_profile, "plain", now=NOW
        )
    wrong = staged_spec()
    wrong["disaggregation"]["mode"] = "vllm-nixl"
    with pytest.raises(ValidationError):
        ModelCreate.model_validate(wrong)


async def staged_setup(db, monkeypatch, tmp_path):
    model, rows, worker_lock, row_lock, args = await scheduled_binding.setup(
        db, monkeypatch
    )
    _, profile, data, path, _ = staged_fixture(tmp_path)
    worker = worker_lock.return_value
    worker.ip = "127.0.0.1"
    data.update(
        worker_id=worker.id,
        worker_uuid=worker.worker_uuid,
        worker_server_generation=str(
            worker.status.native_bw150_inventory.server_generation
        ),
    )
    path.write_text(json.dumps([data]))
    path.chmod(0o600)
    monkeypatch.setenv("GPUSTACK_DEEPLINK_BW150_STAGED_REVIEW_POLICY_FILE", str(path))
    execution = binding.load_pd_execution_model.return_value
    execution.disaggregation.deeplink_staged_profile = profile
    execution.disaggregation.mode = "custom"
    args.pop("reviewed_artifacts")
    args.pop("minimum_vram_bytes")
    return model, rows, worker_lock, row_lock, args, data, path


@pytest.mark.asyncio
async def test_staged_current_scheduler_reservation(db, monkeypatch, tmp_path):
    model, rows, worker_lock, row_lock, args, _, _ = await staged_setup(
        db, monkeypatch, tmp_path
    )
    model.disaggregation = None
    async with AsyncSession(db) as session:
        proof = await binding.resolve_staged_bw150_scheduled_pair(session, **args)
    assert (proof.model_id, proof.revision_id, proof.execution_id) == (9, 6, "exec1")
    assert (proof.prefill_instance_id, proof.decode_instance_id) == (12, 10)
    assert (
        proof.pair.prefill.device.gpu_index,
        proof.pair.decode.device.gpu_index,
    ) == (0, 1)
    assert [c.args[1] for c in row_lock.await_args_list] == [10, 12]
    assert all(
        c.kwargs == {"for_update": True, "refresh": True}
        for c in row_lock.await_args_list
    )
    assert worker_lock.await_count == 2


def _invalidate_staged_policy(failure, execution, worker_lock, monkeypatch):
    if failure == "missing-profile":
        execution.disaggregation = None
    elif failure == "missing-revision":
        binding.load_pd_execution_model.side_effect = ConflictException(
            message="missing"
        )
    elif failure == "stock-mode":
        execution.disaggregation.mode = "vllm-nixl"
    elif failure == "multi-prefill":
        execution.roles[0].replicas = 2
    elif failure == "worker-principal":
        worker_lock.return_value.system_principal_id = 88
    elif failure == "no-policy":
        monkeypatch.delenv("GPUSTACK_DEEPLINK_BW150_STAGED_REVIEW_POLICY_FILE")
    else:
        raise AssertionError(f"unhandled case: {failure}")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        "same-member",
        "wrong-owner",
        "wrong-role",
        "pending",
        "draining",
        "old-revision",
        "wrong-group",
        "multi-gpu",
        "underclaim",
        "overclaim",
        "same-card",
        "no-claim",
        "wrong-claim",
        "missing-profile",
        "missing-revision",
        "stock-mode",
        "multi-prefill",
        "worker-principal",
        "no-policy",
    ],
)
async def test_staged_invalid_scheduler_reservations(
    db, monkeypatch, tmp_path, failure
):
    model, rows, worker_lock, _, args, data, path = await staged_setup(
        db, monkeypatch, tmp_path
    )
    row = rows[12]
    execution = binding.load_pd_execution_model.return_value
    if failure == "same-member":
        args["decode_instance_id"] = 12
    elif failure == "wrong-owner":
        row.owner_principal_id = 99
    elif failure == "wrong-role":
        row.role = "decode"
    elif failure == "pending":
        row.state = ModelInstanceStateEnum.PENDING
    elif failure == "draining":
        row.draining_since = args["now"]
    elif failure == "old-revision":
        row.pd_revision_id = 5
    elif failure == "wrong-group":
        row.group_id = "9-exec0"
    elif failure == "multi-gpu":
        row.gpu_indexes = [0, 1]
    elif failure == "underclaim":
        row.computed_resource_claim.vram[0] = 1023
    elif failure == "overclaim":
        row.computed_resource_claim.vram[0] = 1 << 60
    elif failure == "same-card":
        rows[10].gpu_indexes = [0]
        rows[10].computed_resource_claim.vram = {0: 1024}
    elif failure == "no-claim":
        row.computed_resource_claim = None
    elif failure == "wrong-claim":
        row.computed_resource_claim.vram = {1: 1024}
    else:
        _invalidate_staged_policy(failure, execution, worker_lock, monkeypatch)
    async with AsyncSession(db) as session:
        with pytest.raises(DeepLinkArtifactMismatch):
            await binding.resolve_staged_bw150_scheduled_pair(session, **args)


@pytest.mark.asyncio
async def test_staged_schema_does_not_activate_scheduler_or_stock_worker(monkeypatch):
    from gpustack.policies.worker_filters.pd_mode_filter import PDModeRuntimeFilter
    from gpustack.server.pd import deeplink_reservation_seal as seal
    from gpustack.worker import serve_manager

    model = ModelCreate.model_validate(staged_spec())
    workers, reasons = await PDModeRuntimeFilter(model).filter([object()])
    assert workers == [] and "activation is not enabled" in reasons[0]
    session = NS(rollback=AsyncMock(), flush=AsyncMock(), commit=AsyncMock())
    rows = [NS(role="prefill", adapter_state={}), NS(role="decode", adapter_state={})]
    assert seal.native_bw150_requires_atomic_group(model)
    assert not await seal.guard_native_bw150_placement(session, model, rows)
    session.rollback.assert_awaited_once()
    session.flush.assert_not_called()
    session.commit.assert_not_called()
    assert all(row.adapter_state == {} for row in rows)

    monkeypatch.setattr(
        serve_manager, "native_model_for_worker", Mock(return_value=None)
    )
    manager = NS(_clientset=object(), _read_instance_model=Mock(return_value=model))
    with pytest.raises(
        RuntimeError, match="staged BW150 Worker activation is not enabled"
    ):
        serve_manager.ServeManager._read_role_model(manager, NS(role="prefill"))
