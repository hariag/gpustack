from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from tokenflash.scheduler import group_capacity
from tokenflash.scheduler.offer_slot import OfferSlot
from tokenflash.utils.dynamo import DYNAMO_LMCACHE_MODE, dynamo_cache_memory


@pytest.mark.asyncio
async def test_group_offer_passes_dynamo_role_and_keeps_lmcache_claim_separate(
    monkeypatch,
):
    capacity = group_capacity.GroupCapacity.__new__(group_capacity.GroupCapacity)
    model = SimpleNamespace(
        backend="Dynamo",
        replicas=1,
        disaggregation=SimpleNamespace(mode=DYNAMO_LMCACHE_MODE),
    )
    capacity._projected = {
        role: group_capacity._RoleProjection(model, False, role=role)
        for role in ("prefill", "decode")
    }
    capacity._projection_keys = {}
    capacity._worker_offer_cache = {}
    capacity._placement_metadata_scope = nullcontext
    calls = []

    def selector(*args, role, **kwargs):
        calls.append((role, dynamo_cache_memory(DYNAMO_LMCACHE_MODE, role)))

    async def count_offer_slots(make_selector, workers, model_instances, limit):
        make_selector(model_instances)
        return OfferSlot(worker_id=workers[0].id)

    monkeypatch.setattr(capacity, "_selector", selector)
    monkeypatch.setattr(group_capacity, "count_offer_slots", count_offer_slots)
    worker = SimpleNamespace(id=1)
    capacity._workers = {worker.id: worker}
    for role in ("prefill", "decode", "prefill", "decode"):
        await capacity._worker_offer(role, capacity._projected[role], worker, [], 1, ())
    assert calls == [
        ("prefill", dynamo_cache_memory(DYNAMO_LMCACHE_MODE, "prefill")),
        ("decode", 0),
    ]
    assert calls[0][1] > 0
