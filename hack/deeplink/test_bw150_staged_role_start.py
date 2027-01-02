"""Sealed staged preparation/start/active proof with separate port authority."""

from copy import deepcopy
from datetime import timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.schemas.deeplink_staged_host import (
    BW150StagedBoundRole,
    BW150StagedRolePair,
    BW150StagedRuntimeArtifact,
    BW150StagedScheduledPair,
)
from gpustack.schemas.models import ModelInstanceStateEnum as State
from gpustack.server.pd import deeplink_role_start_read as read
from gpustack.server.pd import deeplink_reservation_seal as seal
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from hack.deeplink.test_bw150_role_start_read import setup
from hack.deeplink import test_bw150_staged_scheduler as staged_scheduler
from hack.deeplink.test_bw150_staged_review_contract import staged_fixture

db = staged_scheduler.db


def ports(row, port):
    row.port, row.ports, row.named_ports = port, [port], None


def setup_read(monkeypatch, tmp_path):
    model, member, peer, session, policy, steps, native_resolver, args = setup(
        monkeypatch
    )
    _, profile, data, _, _ = staged_fixture(tmp_path)
    native = native_resolver.return_value
    artifact = BW150StagedRuntimeArtifact.model_validate(data["artifact"])
    pair = BW150StagedRolePair(
        **{
            role: BW150StagedBoundRole.model_validate(
                getattr(native, role).model_dump()
                | {"artifact": artifact.model_dump(), "minimum_vram_bytes": 512}
            )
            for role in ("prefill", "decode")
        }
    )
    model.disaggregation.deeplink_staged_profile = profile
    model.disaggregation.mode = "custom"
    roles = {row.role: row for row in (member, peer)}
    proof = BW150StagedScheduledPair(
        model_id=model.id,
        revision_id=member.pd_revision_id,
        execution_id=model.pd_revision_state.execution_id,
        prefill_instance_id=roles["prefill"].id,
        decode_instance_id=roles["decode"].id,
        pair=pair,
    ).model_dump(mode="json")
    for row in (member, peer):
        row.adapter_state = {seal.STAGED_ADAPTER_NAMESPACE: deepcopy(proof)}
    ports(member, 30000)
    member.resolved_path = "/models/reviewed"
    resolver = AsyncMock(return_value=pair)
    monkeypatch.setattr(read, "resolve_staged_bw150_role_pair", resolver)
    return model, member, peer, session, policy, steps, native_resolver, resolver, args


@pytest.mark.asyncio
async def test_staged_preparation_start_active_and_current_heartbeat(
    monkeypatch, tmp_path
):
    model, member, peer, session, policy, steps, native_resolver, resolver, args = (
        setup_read(monkeypatch, tmp_path)
    )
    member.state = State.SCHEDULED
    member.port, member.ports, member.named_ports = None, [], None
    peer.state = State.INITIALIZING
    prep = await read.read_staged_bw150_role_preparation(session, **args)
    assert prep.role == "decode" and prep.named_port_bands == ()
    assert steps == [
        ("worker", 73),
        ("member", peer.id),
        ("member", member.id),
        ("model", model.id),
        ("revision", member.pd_revision_id),
    ]
    member.state = State.STARTING
    ports(member, 30000)
    peer.state = State.RUNNING
    ports(peer, 31000)
    old = resolver.return_value
    resolver.return_value = BW150StagedRolePair(
        **{
            role: getattr(old, role).model_copy(
                update={
                    "server_sequence": old.prefill.server_sequence + 1,
                    "received_at": old.prefill.received_at + timedelta(seconds=1),
                }
            )
            for role in ("prefill", "decode")
        }
    )
    start = await read.read_staged_bw150_role_start_v1(session, **args)
    assert start.role_binding == resolver.return_value.decode
    assert start.ports.api == 30000 and start.resolved_model_path == "/models/reviewed"
    assert start.restart_count == prep.restart_count == 2
    member.state = State.RUNNING
    active = await read.read_staged_bw150_active_proof(
        session, expected_api_port=30000, **args
    )
    assert active.model_id == model.id
    assert active.pair.decode.worker_id == 73
    policy.assert_not_called()
    native_resolver.assert_not_awaited()
    session.commit.assert_not_called()


def _invalidate_staged_runtime(failure, member, peer, model):
    if failure == "wrong-state":
        member.state = State.RUNNING
    elif failure == "peer-error":
        peer.state = State.ERROR
    elif failure == "extra-ports":
        member.ports.append(30001)
    elif failure == "named-port":
        member.named_ports = {"kv_side_channel": 30001}
    elif failure == "port-overlap":
        peer.state = State.STARTING
        ports(peer, 30000)
    elif failure == "unresolved-path":
        member.resolved_path = None
    elif failure == "relative-path":
        member.resolved_path = "models/reviewed"
    elif failure == "noncanonical-path":
        member.resolved_path = "/models//reviewed"
    elif failure == "wrong-mode":
        model.disaggregation.mode = "vllm-nixl"
    else:
        raise AssertionError(f"unhandled case: {failure}")


def _invalidate_staged_artifact(failure, resolver):
    old = resolver.return_value
    updates = {}
    if failure == "old-generation":
        updates["server_generation"] = uuid4()
    elif failure == "old-sequence":
        updates["server_sequence"] = old.prefill.server_sequence - 1
    elif failure == "changed-artifact":
        updates["artifact"] = old.prefill.artifact.model_copy(
            update={"image_config_digest": "sha256:" + "f" * 64}
        )
    else:
        updates["minimum_vram_bytes"] = 513
    resolver.return_value = BW150StagedRolePair(
        **{
            role: getattr(old, role).model_copy(update=updates)
            for role in ("prefill", "decode")
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        "attempt",
        "principal",
        "other-peer",
        "vram",
        "peer-vram",
        "off",
        "wrong-role",
        "missing-seal",
        "different-seal",
        "native-seal",
        "old-generation",
        "old-sequence",
        "changed-artifact",
        "changed-minimum",
        "wrong-state",
        "peer-error",
        "overclaim",
        "extra-ports",
        "named-port",
        "port-overlap",
        "unresolved-path",
        "relative-path",
        "noncanonical-path",
        "wrong-mode",
    ],
)
async def test_staged_start_rejects_invalid(monkeypatch, tmp_path, failure):
    model, member, peer, session, _, _, _, resolver, args = setup_read(
        monkeypatch, tmp_path
    )
    if failure == "attempt":
        member.restart_count += 1
    elif failure == "principal":
        args["worker_system_principal_id"] = 20
    elif failure == "other-peer":
        peer.worker_id += 1
    elif failure == "vram":
        member.computed_resource_claim.vram[member.gpu_indexes[0]] = 128
    elif failure == "peer-vram":
        peer.computed_resource_claim.vram[peer.gpu_indexes[0]] = 128
    elif failure == "overclaim":
        member.computed_resource_claim.vram[member.gpu_indexes[0]] = 1 << 60
    elif failure == "off":
        resolver.side_effect = DeepLinkArtifactMismatch("review off")
    elif failure == "wrong-role":
        member.role = "router"
    elif failure == "missing-seal":
        member.adapter_state = {}
    elif failure == "different-seal":
        peer.adapter_state[seal.STAGED_ADAPTER_NAMESPACE]["revision_id"] += 1
    elif failure == "native-seal":
        member.adapter_state[seal.ADAPTER_NAMESPACE] = {}
    elif failure in (
        "old-generation",
        "old-sequence",
        "changed-artifact",
        "changed-minimum",
    ):
        _invalidate_staged_artifact(failure, resolver)
    else:
        _invalidate_staged_runtime(failure, member, peer, model)
    with pytest.raises(DeepLinkArtifactMismatch):
        await read.read_staged_bw150_role_start_v1(session, **args)
    session.commit.assert_not_called()


@pytest.mark.asyncio
async def test_active_checks_current_api_and_prep_cannot_reuse_ports(
    monkeypatch, tmp_path
):
    _, member, _, session, _, _, _, _, args = setup_read(monkeypatch, tmp_path)
    with pytest.raises(DeepLinkArtifactMismatch, match="API port changed"):
        await read.read_staged_bw150_active_proof(
            session, expected_api_port=9999, **args
        )
    member.state = State.SCHEDULED
    with pytest.raises(DeepLinkArtifactMismatch, match="unexpected existing ports"):
        await read.read_staged_bw150_role_preparation(session, **args)
    with pytest.raises(DeepLinkArtifactMismatch, match="not active"):
        await read.read_staged_bw150_active_proof(
            session, expected_api_port=30000, **args
        )


@pytest.mark.asyncio
async def test_staged_seal_atomic_and_independent(db, monkeypatch, tmp_path):
    model, rows, _, _, _, _, _ = await staged_scheduler.staged_setup(
        db, monkeypatch, tmp_path
    )
    from gpustack.server.pd import deeplink_scheduled_binding as binding

    model.disaggregation = binding.load_pd_execution_model.return_value.disaggregation
    for row in rows.values():
        row.adapter_state = {"other": {"value": 1}}
    async with AsyncSession(db) as session:
        proof = await seal.seal_staged_bw150_placement(
            session, model, list(rows.values())
        )
        serialized = proof.model_dump(mode="json", exclude_none=True)
        assert all(
            row.adapter_state[seal.STAGED_ADAPTER_NAMESPACE] == serialized
            for row in rows.values()
        )
        assert all(row.adapter_state["other"] == {"value": 1} for row in rows.values())
        assert all(
            seal.ADAPTER_NAMESPACE not in row.adapter_state for row in rows.values()
        )
        rows[10].adapter_state[seal.ADAPTER_NAMESPACE] = {"other": True}
        before = deepcopy(rows[12].adapter_state)
        with pytest.raises(
            DeepLinkArtifactMismatch, match="native reservation must be retired"
        ):
            await seal.seal_staged_bw150_placement(session, model, list(rows.values()))
        assert rows[12].adapter_state == before
        assert session.in_transaction()
