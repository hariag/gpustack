"""Staged binding uses real current-generation rows and strict private types."""

import json
from datetime import timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.schemas.deeplink_local_launch import BW150BoundRole, BW150RolePorts
from gpustack.schemas.deeplink_staged_host import (
    BW150StagedRolePair,
    BW150StagedRolePorts,
    BW150StagedRolePreparationV1,
    BW150StagedRoleStartV1,
    BW150StagedScheduledPair,
)
from gpustack.schemas.workers import WorkerStateEnum
from gpustack.server.deeplink_inventory_generation import rotate_generation
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from gpustack.server.pd.deeplink_native_binding import (
    resolve_native_bw150_role_pair,
    resolve_staged_bw150_role_pair,
)
from hack.deeplink import test_bw150_native_launch as native_launch
from hack.deeplink.test_bw150_staged_review_contract import staged_fixture

db = native_launch.db


async def staged_current(db, monkeypatch, tmp_path):
    native, artifact, worker, lock, kwargs = await native_launch.current(
        db, monkeypatch
    )
    worker.ip = "127.0.0.1"
    _, profile, data, path, _ = staged_fixture(tmp_path)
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
    kwargs.pop("reviewed_artifacts")
    return native, artifact, profile, worker, lock, kwargs, data, path


@pytest.mark.asyncio
async def test_staged_current_binding_and_transport_separation(
    db, monkeypatch, tmp_path
):
    native, a, profile, worker, lock, k, _, _ = await staged_current(
        db, monkeypatch, tmp_path
    )
    async with AsyncSession(db) as session:
        pair = await resolve_staged_bw150_role_pair(session, profile, **k)
        with pytest.raises(DeepLinkArtifactMismatch):
            await resolve_native_bw150_role_pair(
                session, profile, reviewed_artifacts=(pair.prefill.artifact,), **k
            )
        with pytest.raises(DeepLinkArtifactMismatch):
            await resolve_staged_bw150_role_pair(session, native, **k)
    assert lock.await_args.kwargs == {"for_update": True, "refresh": True}
    assert (pair.prefill.device.gpu_index, pair.decode.device.gpu_index) == (0, 1)
    assert pair.prefill.artifact == pair.decode.artifact
    with pytest.raises(ValidationError):
        BW150BoundRole.model_validate(pair.prefill.model_dump())
    with pytest.raises(ValidationError):
        BW150RolePorts.model_validate({"api": 20001})
    valid = BW150StagedRolePorts(api=20001)
    with pytest.raises(ValidationError):
        BW150StagedRolePorts.model_validate({"api": 20001, "nixl": 20002})
    with pytest.raises(ValidationError):
        BW150StagedRolePorts(api=True)
    start = BW150StagedRoleStartV1(
        model_id=1,
        revision_id=2,
        model_instance_id=3,
        execution_id="execution",
        restart_count=0,
        role_binding=pair.prefill,
        ports=valid,
        resolved_model_path="/models/reviewed",
        accelerator="BW150",
        runtime="dcu",
        transport="dlslime-staged-host",
    )
    assert start.ports.api == 20001
    with pytest.raises(ValidationError):
        BW150StagedRolePreparationV1(
            model_id=1,
            revision_id=2,
            model_instance_id=3,
            execution_id="execution",
            restart_count=0,
            role="prefill",
            transport="dlslime-staged-host",
            named_port_bands=["kv_side_channel"],
        )
    with pytest.raises(ValidationError):
        BW150StagedScheduledPair(
            model_id=1,
            revision_id=2,
            execution_id="execution",
            prefill_instance_id=3,
            decode_instance_id=3,
            pair=pair,
        )
    modified = pair.decode.model_copy(update={"device": pair.prefill.device})
    with pytest.raises(ValidationError):
        BW150StagedRolePair(prefill=pair.prefill, decode=modified)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        "scope",
        "worker",
        "expired",
        "same-index",
        "bool-index",
        "old-generation",
        "sequence",
        "process",
        "no-receipt",
        "unknown-index",
        "disabled",
        "policy-worker",
        "policy-generation",
        "capacity",
    ],
)
async def test_staged_binding_rejects_invalid(db, monkeypatch, tmp_path, failure):
    _, _, profile, worker, _, k, data, path = await staged_current(
        db, monkeypatch, tmp_path
    )
    if failure == "scope":
        k["owner_principal_id"] = 9
    elif failure == "worker":
        worker.state = WorkerStateEnum.NOT_READY
    elif failure == "expired":
        k["now"] += timedelta(minutes=6)
    elif failure == "same-index":
        k["decode_index"] = 0
    elif failure == "bool-index":
        k["prefill_index"] = False
    elif failure == "old-generation":
        async with AsyncSession(db) as session:
            await rotate_generation(session, 73, "b" * 64)
            await session.commit()
    elif failure == "sequence":
        worker.status.native_bw150_inventory = (
            worker.status.native_bw150_inventory.model_copy(
                update={"server_sequence": 2}
            )
        )
    elif failure == "process":
        worker.status.native_bw150_inventory = (
            worker.status.native_bw150_inventory.model_copy(
                update={"process_incarnation": uuid4()}
            )
        )
    elif failure == "no-receipt":
        worker.status.native_bw150_inventory = None
    elif failure == "unknown-index":
        k["decode_index"] = 3
    elif failure == "disabled":
        monkeypatch.delenv("GPUSTACK_DEEPLINK_BW150_STAGED_REVIEW_POLICY_FILE")
    elif failure == "policy-worker":
        data["worker_id"] = 99
        path.write_text(json.dumps([data]))
    elif failure == "policy-generation":
        data["worker_server_generation"] = str(uuid4())
        path.write_text(json.dumps([data]))
    elif failure == "capacity":
        data["prefill_minimum_vram_bytes"] = 1 << 60
        path.write_text(json.dumps([data]))
    async with AsyncSession(db) as session:
        with pytest.raises(DeepLinkArtifactMismatch):
            await resolve_staged_bw150_role_pair(session, profile, **k)
