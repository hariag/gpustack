"""Atomic private review seal stays in the scheduler transaction on both roles."""

from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest
from gpustack.server.pd import deeplink_reservation_seal as seal
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from hack.deeplink.test_bw150_local_pd import fixtures
from hack.deeplink.test_bw150_native_launch import setup


def data(monkeypatch):
    p, *_ = fixtures()
    a = setup(p)
    model = NS(id=5, disaggregation=NS(deeplink_staged_profile=p))
    rows = [
        NS(
            id=3, role="prefill", worker_id=7, adapter_state={"other": {"key": "value"}}
        ),
        NS(id=4, role="decode", worker_id=7, adapter_state=None),
    ]
    policy = NS(
        artifact=a, prefill_minimum_vram_bytes=1024, decode_minimum_vram_bytes=2048
    )
    reader = Mock(return_value=policy)
    proof = Mock()
    proof.model_dump.return_value = {
        "model_id": 5,
        "prefill_instance_id": 3,
        "decode_instance_id": 4,
    }
    resolver = AsyncMock(return_value=proof)
    monkeypatch.setattr(seal, "get_bw150_review_policy", reader)
    monkeypatch.setattr(seal, "resolve_native_bw150_scheduled_pair", resolver)
    session = NS(flush=AsyncMock(), commit=AsyncMock())
    return model, rows, policy, reader, proof, resolver, session


@pytest.mark.asyncio
async def test_seal_writes_both_in_same_txn_and_preserves_other_adapter(monkeypatch):
    model, rows, policy, reader, proof, resolver, session = data(monkeypatch)
    assert await seal.seal_native_bw150_placement(session, model, rows) == proof
    resolver.assert_awaited_once_with(
        session,
        model_id=5,
        worker_id=7,
        prefill_instance_id=3,
        decode_instance_id=4,
        reviewed_artifacts=(policy.artifact,),
        minimum_vram_bytes=(1024, 2048),
    )
    assert session.flush.await_count == 2
    session.commit.assert_not_called()
    assert rows[0].adapter_state["other"] == {"key": "value"}
    assert (
        rows[0].adapter_state[seal.ADAPTER_NAMESPACE]
        == rows[1].adapter_state[seal.ADAPTER_NAMESPACE]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", ["missing", "split", "no-policy", "stale-proof", "old-seal"]
)
async def test_failures_do_not_seal_one_role(monkeypatch, failure):
    model, rows, policy, reader, proof, resolver, session = data(monkeypatch)
    if failure == "missing":
        rows.pop()
    elif failure == "split":
        rows[1].worker_id = 8
    elif failure == "no-policy":
        reader.side_effect = DeepLinkArtifactMismatch("off")
    elif failure == "stale-proof":
        resolver.side_effect = DeepLinkArtifactMismatch("stale")
    elif failure == "old-seal":
        rows[1].adapter_state = {seal.ADAPTER_NAMESPACE: {"old": True}}
    with pytest.raises(DeepLinkArtifactMismatch):
        await seal.seal_native_bw150_placement(session, model, rows)
    assert rows[0].adapter_state == {"other": {"key": "value"}}
    session.commit.assert_not_called()


@pytest.mark.asyncio
async def test_guard_rolls_back_on_rejected_seal(monkeypatch):
    model, rows, _, reader, _, _, session = data(monkeypatch)
    session.rollback = AsyncMock()
    reader.side_effect = DeepLinkArtifactMismatch("off")
    assert seal.native_bw150_requires_atomic_group(model)
    assert not await seal.guard_native_bw150_placement(session, model, rows)
    session.rollback.assert_awaited_once()
    session.commit.assert_not_called()


@pytest.mark.asyncio
async def test_guard_leaves_other_profiles_unmodified(monkeypatch):
    model, rows, _, reader, _, _, session = data(monkeypatch)
    session.rollback = AsyncMock()
    model.disaggregation = None
    assert not seal.native_bw150_requires_atomic_group(model)
    assert await seal.guard_native_bw150_placement(session, model, rows)
    session.rollback.assert_not_called()
    session.flush.assert_not_called()
    reader.assert_not_called()
