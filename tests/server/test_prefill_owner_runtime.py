import asyncio
from dataclasses import replace
from types import SimpleNamespace as Obj

import pytest

from gpustack.prefill_owner_runtime import (
    Binding,
    NativeOwnerNotInstalled,
    NativePin,
    NativePrefill,
    NativeReadback,
    OwnerRuntimeError,
    WorkerOwnedPrefillRuntime,
    observe_device_future,
)

B = Binding(1, 2, 3, 0, 9, 10, "group", "spec", "engine-epoch", 2)
ATTEMPT = "f" * 32


def command(**override):
    fields = vars(B).copy()
    fields.update(attempt=ATTEMPT, lease=None, token_ids=[1, 2, 3], max_tokens=2)
    return Obj(**(fields | override))


class Engine:
    def __init__(self, mode="ok"):
        self.mode = mode
        self.trace = []
        self.waiting = asyncio.Event()
        self.aborted = asyncio.Event()

    async def hold(self, attempt, tokens, maximum):
        self.trace.append(("hold", attempt))
        self.waiting.set()
        if self.mode == "blocked":
            await asyncio.Event().wait()
        if self.mode == "miss":
            return None
        return NativePin("internal-prefill-101", 2)

    async def resume(self, attempt, native):
        self.trace.append(("resume", attempt))
        result = NativeReadback(0, attempt, native, B.epoch, 2, True, True)
        variants = {
            "foreign": (result, replace(result, rank=1, native_id="foreign")),
            "failed": (result, replace(result, rank=1, succeeded=False)),
            "missing-event": (result, replace(result, rank=1, device_completed=False)),
            "stale": (result, replace(result, rank=1, epoch="old")),
            "duplicate": (result, result),
            "partial": (result,),
        }
        return NativePrefill(
            variants.get(self.mode, (result, replace(result, rank=1))), "transport"
        )

    async def abort(self, attempt):
        self.trace.append(("abort", attempt))
        self.aborted.set()


@pytest.mark.asyncio
async def test_same_native_request_runs_once_and_ranks_do_not_sum():
    engine, rt = Engine(), WorkerOwnedPrefillRuntime()
    await rt.register(B, engine)
    try:
        pinned = await rt.reserve(1, command())
        claimed = command(lease=pinned["reservation"])
        assert (await rt.status(1, claimed))["active"]
        result = await rt.resume(1, claimed)
        assert result["tokens"] == 2 and result["native_id"] == pinned["native_id"]
        assert (await rt.status(1, claimed))["active"]
        with pytest.raises(OwnerRuntimeError):
            await rt.resume(1, claimed)
        assert await rt.release(1, claimed) == {"released": True}
        assert await rt.release(1, claimed) == {"released": True}
        assert engine.trace == [
            ("hold", ATTEMPT),
            ("resume", ATTEMPT),
            ("abort", ATTEMPT),
        ]
    finally:
        await rt.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode", ["foreign", "failed", "missing-event", "stale", "duplicate", "partial"]
)
async def test_false_or_partial_rank_never_confirms_cache(mode):
    engine, rt = Engine(mode), WorkerOwnedPrefillRuntime()
    await rt.register(B, engine)
    try:
        pin = await rt.reserve(1, command())
        with pytest.raises(OwnerRuntimeError):
            await rt.resume(1, command(lease=pin["reservation"]))
        assert engine.aborted.is_set()
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_cancel_pending_dormant_request_fences_replay():
    engine, rt = Engine("blocked"), WorkerOwnedPrefillRuntime()
    await rt.register(B, engine)
    try:
        interrupted = asyncio.create_task(rt.reserve(1, command()))
        await engine.waiting.wait()
        interrupted.cancel()
        with pytest.raises(asyncio.CancelledError):
            await interrupted
        assert await rt.release(1, command()) == {"released": True}
        with pytest.raises(OwnerRuntimeError):
            await rt.reserve(1, command())
        assert engine.trace == [("hold", ATTEMPT), ("abort", ATTEMPT)]
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_release_before_delayed_reserve_has_no_native_work():
    engine, rt = Engine(), WorkerOwnedPrefillRuntime()
    await rt.register(B, engine)
    try:
        assert await rt.release(1, command()) == {"released": True}
        with pytest.raises(OwnerRuntimeError):
            await rt.reserve(1, command())
        assert not engine.trace
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_unregistered_engine_returns_explicitly_unsupported():
    rt = WorkerOwnedPrefillRuntime()
    with pytest.raises(NativeOwnerNotInstalled):
        await rt.reserve(1, command())
    await rt.close()


@pytest.mark.asyncio
async def test_epoch_unregister_releases_no_fd_or_stale_resume():
    engine, rt = Engine(), WorkerOwnedPrefillRuntime()
    await rt.register(B, engine)
    try:
        pin = await rt.reserve(1, command())
        await rt.unregister(B)
        await rt.register(replace(B, restart=1, epoch="new"), Engine())
        with pytest.raises(OwnerRuntimeError):
            await rt.resume(1, command(lease=pin["reservation"]))
        assert engine.aborted.is_set()
    finally:
        await rt.close()


@pytest.mark.asyncio
async def test_expired_hold_reaped_without_client_followup():
    engine, rt = Engine(), WorkerOwnedPrefillRuntime(ttl=0.05, reap_interval=0.01)
    await rt.register(B, engine)
    try:
        await rt.reserve(1, command())
        await asyncio.wait_for(engine.aborted.wait(), 0.5)
        assert engine.trace[-1] == ("abort", ATTEMPT)
    finally:
        await rt.close()


@pytest.mark.parametrize(
    ("response", "completion_event", "can_observe"),
    [
        (True, object(), True),
        (True, None, False),
        (False, object(), False),
        (1, object(), False),
    ],
)
def test_device_future_callback_only_admits_actual_true_and_event(
    response, completion_event, can_observe
):
    class ExactDevice:
        event_ = completion_event

        def result(self):
            return response

    records = []
    proxy = observe_device_future(
        ExactDevice(),
        ExactDevice,
        attempt=ATTEMPT,
        binding=B,
        native_id="native",
        rank=0,
        tokens=2,
        record=records.append,
    )
    assert proxy.result() is response
    assert proxy.result() is response
    assert len(records) == int(can_observe)
