import asyncio
from copy import copy

import pytest

from gpustack.worker.deeplink_staged_admission import (
    IsolatedStagedSingleFlight,
    StagedAdmissionRejected,
)


@pytest.mark.parametrize("status_code", [429, 503])
def test_admission_rejection_preserves_status_and_reason_when_copied(status_code):
    original = StagedAdmissionRejected(status_code, "Busy")
    copied = copy(original)
    assert copied.status_code == original.status_code == status_code
    assert str(copied) == str(original) == "Busy"


@pytest.mark.asyncio
async def test_four_clients_execute_in_order_without_overlap():
    admission = IsolatedStagedSingleFlight()
    active = 0
    order = []

    async def run(index):
        nonlocal active

        async def execute():
            nonlocal active
            active += 1
            assert active == 1
            order.append(index)
            await asyncio.sleep(0.005)
            active -= 1
            return index

        return await admission.run(lambda: True, execute)

    assert await asyncio.gather(*(run(i) for i in range(4))) == list(range(4))
    assert order == list(range(4))


@pytest.mark.asyncio
async def test_full_queue_and_waiter_cancellation_do_not_leak_capacity():
    admission = IsolatedStagedSingleFlight(max_clients=2)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def held():
        entered.set()
        await release.wait()
        return "ok"

    running = asyncio.create_task(admission.run(lambda: True, held))
    await entered.wait()
    queued = asyncio.create_task(admission.run(lambda: True, held))
    await asyncio.sleep(0)
    with pytest.raises(StagedAdmissionRejected) as exc:
        await admission.run(lambda: True, held)
    assert exc.value.status_code == 429
    queued.cancel()
    with pytest.raises(asyncio.CancelledError):
        await queued
    release.set()
    assert await running == "ok"
    assert await admission.run(lambda: True, held) == "ok"


@pytest.mark.asyncio
async def test_timeout_while_waiting_and_after_slot_with_unproven_drain():
    admission = IsolatedStagedSingleFlight(wait_seconds=0.02)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def held():
        entered.set()
        await release.wait()

    async def never():
        pytest.fail("execution must not start")

    running = asyncio.create_task(admission.run(lambda: True, held))
    await entered.wait()
    with pytest.raises(StagedAdmissionRejected) as exc:
        await admission.run(lambda: True, never)
    assert exc.value.status_code == 429
    release.set()
    await running
    with pytest.raises(StagedAdmissionRejected) as exc:
        await admission.run(lambda: False, never)
    assert exc.value.status_code == 503
    await admission.run(lambda: True, held)


@pytest.mark.asyncio
async def test_cancelled_execution_cannot_imply_drain():
    admission = IsolatedStagedSingleFlight(wait_seconds=0.03)
    entered = asyncio.Event()
    release = asyncio.Event()
    ready = True

    async def execute():
        nonlocal ready
        ready = False
        entered.set()
        await release.wait()

    async def never():
        pytest.fail("execution must not start")

    running = asyncio.create_task(admission.run(lambda: ready, execute))
    await entered.wait()
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    with pytest.raises(StagedAdmissionRejected) as exc:
        await admission.run(lambda: ready, never)
    assert exc.value.status_code == 503


@pytest.mark.parametrize(
    "options",
    [
        {"max_clients": 5},
        {"max_clients": True},
        {"wait_seconds": 0},
        {"wait_seconds": 31},
    ],
)
def test_invalid_limits(options):
    with pytest.raises(ValueError):
        IsolatedStagedSingleFlight(**options)
