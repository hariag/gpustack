from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from gpustack.server.pd import deeplink_role_start_read as read
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from gpustack.schemas.models import Model, ModelInstance
from gpustack.schemas.workers import Worker
from hack.deeplink.test_bw150_role_start import data


def setup(monkeypatch):
    model, member, peer, current = data("decode")
    member.restart_count = 2
    rows = {row.id: row for row in (member, peer)}
    steps = []
    worker = NS(deleted_at=None, system_principal_id=19)
    session = NS(commit=AsyncMock(), rollback=AsyncMock())

    async def lock_worker(s, id_, **kwargs):
        assert s is session and kwargs == dict(for_update=True, refresh=True)
        steps.append(("worker", id_))
        return worker

    async def lock_member(s, id_, **kwargs):
        assert s is session and kwargs == dict(for_update=True, refresh=True)
        steps.append(("member", id_))
        return rows[id_]

    async def read_model(s, id_, **kwargs):
        assert s is session and kwargs == dict(refresh=True)
        steps.append(("model", id_))
        return model

    async def read_execution(s, m, revision):
        assert s is session and m is model
        steps.append(("revision", revision))
        return NS(
            disaggregation=model.disaggregation,
            roles=[NS(name="prefill", replicas=1), NS(name="decode", replicas=1)],
        )

    monkeypatch.setattr(Worker, "one_by_id", lock_worker)
    monkeypatch.setattr(ModelInstance, "one_by_id", lock_member)
    monkeypatch.setattr(Model, "one_by_id", read_model)
    monkeypatch.setattr(read, "load_pd_execution_model", read_execution)
    policy = Mock(
        return_value=NS(
            artifact=current.decode.artifact,
            prefill_minimum_vram_bytes=512,
            decode_minimum_vram_bytes=512,
        )
    )
    monkeypatch.setattr(read, "get_bw150_review_policy", policy)
    pair = AsyncMock(return_value=current)
    monkeypatch.setattr(read, "resolve_native_bw150_role_pair", pair)
    args = dict(
        worker_id=73,
        worker_system_principal_id=19,
        instance_id=member.id,
        peer_id=peer.id,
        expected_restart_count=2,
    )
    return model, member, peer, session, policy, steps, pair, args


@pytest.mark.asyncio
async def test_read_locks_worker_then_sorted_members_and_exact_revision(monkeypatch):
    model, member, peer, session, policy, steps, pair, args = setup(monkeypatch)
    result = await read.read_native_bw150_role_start(session, **args)
    assert result.model_instance_id == member.id
    assert steps == [
        ("worker", 73),
        ("member", peer.id),
        ("member", member.id),
        ("model", model.id),
        ("revision", member.pd_revision_id),
    ]
    assert pair.await_args.kwargs["prefill_index"] == peer.gpu_indexes[0]
    assert pair.await_args.kwargs["decode_index"] == member.gpu_indexes[0]
    assert policy.call_count == 1
    session.commit.assert_not_called()
    session.rollback.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["attempt", "principal", "other-peer", "vram", "off"])
async def test_read_rejects_outdated_or_incomplete_launch_inputs(monkeypatch, case):
    _, member, peer, session, policy, _, pair, args = setup(monkeypatch)
    if case == "attempt":
        member.restart_count += 1
    elif case == "principal":
        args["worker_system_principal_id"] = 20
    elif case == "other-peer":
        peer.worker_id += 1
    elif case == "vram":
        member.computed_resource_claim.vram[member.gpu_indexes[0]] = 128
    elif case == "off":
        policy.side_effect = DeepLinkArtifactMismatch("review is off")
    with pytest.raises(DeepLinkArtifactMismatch):
        await read.read_native_bw150_role_start(session, **args)
    pair.assert_not_awaited()
    session.commit.assert_not_called()


@pytest.mark.asyncio
async def test_prepare_accepts_peer_already_initializing(monkeypatch):
    from gpustack.schemas.models import ModelInstanceStateEnum as State

    _, member, peer, session, _, _, _, args = setup(monkeypatch)
    member.state = State.SCHEDULED
    peer.state = State.INITIALIZING
    result = await read.read_native_bw150_role_preparation(session, **args)
    assert result.role == "decode"
    assert result.restart_count == 2
    assert result.named_port_bands == (
        "kv_side_channel",
        "deeplink_lmcache",
        "deeplink_lmcache_http",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path", [None, "relative", "/", "/model/../fake", "/model/" + chr(0)]
)
async def test_native_v1_rejects_unsafe_resolved_model_path(monkeypatch, path):
    _, member, _, session, _, _, _, args = setup(monkeypatch)
    member.resolved_path = path
    with pytest.raises(DeepLinkArtifactMismatch, match="native model"):
        await read.read_native_bw150_role_start_v1(session, **args)


@pytest.mark.asyncio
async def test_native_v1_returns_persisted_resolved_path_and_attempt(monkeypatch):
    _, member, _, session, _, _, _, args = setup(monkeypatch)
    member.resolved_path = "/models/reviewed"
    result = await read.read_native_bw150_role_start_v1(session, **args)
    assert result.resolved_model_path == member.resolved_path
    assert result.restart_count == 2 and result.inputs.ports.api == member.port
