import asyncio
from types import SimpleNamespace as Obj

import pytest

from gpustack.native_prefill.lmcache058_hooks import (
    guard_lookup,
    mount_scheduler,
    mount_worker,
)
from gpustack.native_prefill.local_control import LocalEngineControl
from gpustack.native_prefill.vllm033_owner import CLAIM_KEY, VLLM033Owner
from gpustack.prefill_owner_runtime import (
    Binding,
    OwnerRuntimeError,
    validate_native_readbacks,
)


B = Binding(1, 2, 3, 0, 4, 5, "group", "spec", "owner", 2)
ATTEMPT = "a" * 32
TOKENS = tuple(range(16))


class DeviceFuture:
    event_ = object()

    def result(self, timeout=None):
        return True


class SchedulerAdapter:
    def __init__(self):
        self.read = []
        self.freed = []
        self.native_result = 8

    def maybe_submit_lookup_request(self, rid, *, packed_token_ids, start=0):
        self.read.append(rid)
        return True

    def check_lookup_result(self, rid):
        return self.native_result

    def free_lookup_locks(self, **kwargs):
        self.freed.append(kwargs)


class WorkerAdapter:
    lmcache_tokens_per_chunk = 4

    def __init__(self, rank):
        self.parallel_strategy = Obj(vllm_world_size=2, vllm_worker_id=rank)
        self.retrieve_futures = {}

    def submit_retrieve_request(
        self, request_id, op, event, cache_salt="", request_configs=None
    ):
        self.retrieve_futures[request_id] = DeviceFuture(), op.flat_block_ids


class AsyncVLLM033Fixture:
    def __init__(self, scheduler, control):
        self.scheduler, self.control = scheduler, control
        self.aborted = []
        self.added = []
        self.real_native = "scheduler-assigned-id-real"
        self.inactive = []

    async def add_request(self, request_id, prompt, params, **kwargs):
        self.added.append(request_id)
        req = Obj(
            request_id=self.real_native,
            prompt_token_ids=prompt["prompt_token_ids"],
            kv_transfer_params=params,
        )
        guard_lookup(req, 0, self.control)
        assert self.scheduler.maybe_submit_lookup_request(
            req.request_id,
            packed_token_ids=bytes(req.prompt_token_ids),
            start=0,
        )
        assert not self.scheduler.maybe_submit_lookup_request(
            req.request_id,
            packed_token_ids=bytes(req.prompt_token_ids),
            start=0,
        )
        self.inactive.append(self.scheduler.check_lookup_result(req.request_id))
        self.inactive.append(self.scheduler.check_lookup_result(req.request_id))

        async def get():
            assert self.scheduler.check_lookup_result(req.request_id) == 8
            configs = self.control.tracker_metadata(req.request_id)
            op = Obj(
                start=0,
                end=8,
                block_ids=[[1, 2]],
                flat_block_ids=[1, 2],
                skip_first_n_tokens=0,
            )
            for i in range(2):
                worker = WorkerAdapter(i)
                mount_worker(worker, self.control, B, DeviceFuture)
                worker.submit_retrieve_request(
                    req.request_id, op, object(), "", configs
                )
                assert (
                    worker.retrieve_futures[req.request_id][0].result(timeout=60)
                    is True
                )
            self.control.finished(req.request_id)
            return Obj(
                finished=True,
                request_id="different-external-id",
                kv_transfer_params={"remote_request_id": req.request_id},
            )

        return Obj(request_id=req.request_id, get=get)

    async def abort(self, request_id, internal=False):
        self.aborted.append((request_id, internal))
        self.control.release_unclaimed(request_id, self.scheduler)
        self.control.finished(request_id)


@pytest.mark.asyncio
async def test_exact_collector_and_native_scheduler_hooks_run_same_held_request():
    control, scheduler = LocalEngineControl(B), SchedulerAdapter()
    mount_scheduler(scheduler, control)
    engine = AsyncVLLM033Fixture(scheduler, control)
    driver = VLLM033Owner(engine, control, lambda cap: {CLAIM_KEY: cap})
    pin = await driver.hold(ATTEMPT, TOKENS, 6)
    assert engine.inactive == [None, None]
    assert len(engine.added) == 1
    assert pin.native_id != engine.added[0]
    result = await driver.resume(ATTEMPT, pin.native_id)
    assert validate_native_readbacks(ATTEMPT, B, pin, result) == 8
    assert result.transport_handle["remote_request_id"] == pin.native_id
    with pytest.raises(OwnerRuntimeError):
        await driver.resume(ATTEMPT, pin.native_id)
    await driver.abort(ATTEMPT)
    assert engine.aborted == [(pin.native_id, True)]
    assert scheduler.read == [pin.native_id]
    assert not scheduler.freed and not driver.pending


@pytest.mark.asyncio
async def test_unclaimed_native_locks_are_explicitly_released_on_abort():
    control, scheduler = LocalEngineControl(B), SchedulerAdapter()
    mount_scheduler(scheduler, control)
    engine = AsyncVLLM033Fixture(scheduler, control)
    driver = VLLM033Owner(engine, control, lambda cap: {CLAIM_KEY: cap})
    pin = await driver.hold(ATTEMPT, TOKENS, 2)
    await driver.abort(ATTEMPT)
    assert scheduler.freed[0]["request_id"] == pin.native_id
    assert scheduler.freed[0]["end"] == 8
    assert not driver.pending


@pytest.mark.asyncio
async def test_unknown_capability_does_not_enroll_public_native_request():
    control = LocalEngineControl(B, deadline=0.05)
    fake = Obj(
        request_id="external-spoof",
        prompt_token_ids=[0],
        kv_transfer_params={CLAIM_KEY: "not-enrolled"},
    )
    guard_lookup(fake, 0, control)
    assert control.for_native(fake.request_id) is None
    await control.enroll(ATTEMPT, "private", TOKENS)
    with pytest.raises(OwnerRuntimeError, match="binding changed"):
        control.bind_native("private", "wrong", (9, 9), 0)
    with pytest.raises(asyncio.TimeoutError):
        await control.released(ATTEMPT, "private")


@pytest.mark.asyncio
async def test_failed_native_add_receives_no_claim_and_uncertain_release_fails():
    class Failure:
        async def add_request(self, request_id, prompt, params, **kwargs):
            self.alias = request_id
            raise TimeoutError

        async def abort(self, request_id, internal=False):
            assert request_id == self.alias and not internal

    control = LocalEngineControl(B, deadline=0.05)
    driver = VLLM033Owner(Failure(), control, lambda cap: {CLAIM_KEY: cap})
    with pytest.raises(TimeoutError):
        await driver.hold(ATTEMPT, TOKENS, 1)
    with pytest.raises(asyncio.TimeoutError):
        await driver.abort(ATTEMPT)
    assert ATTEMPT in driver.pending  # Do not acknowledge uncertain cleanup.


@pytest.mark.asyncio
async def test_fenced_late_enqueue_cannot_begin_lookup_but_can_confirm_abort():
    control = LocalEngineControl(B)
    await control.enroll(ATTEMPT, "private", TOKENS)
    assert await control.fence(ATTEMPT, "private") is None
    request = Obj(
        request_id="native-late",
        prompt_token_ids=list(TOKENS),
        kv_transfer_params={CLAIM_KEY: "private"},
    )
    assert not guard_lookup(request, 0, control)
    assert control.for_native("native-late").submitted is False
    control.finished("native-late")
    await control.released(ATTEMPT, "private")
    assert control.for_native("native-late") is None
