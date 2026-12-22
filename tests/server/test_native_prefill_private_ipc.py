import asyncio
from dataclasses import asdict
import multiprocessing as mp
import os
from contextlib import contextmanager
from time import monotonic, sleep

import pytest

from gpustack.native_prefill.local_control import ATTEMPT, CAPABILITY, EPOCH
from gpustack.native_prefill.private_ipc import PrivateBroker, PrivateRole
from gpustack.prefill_owner_runtime import Binding, observe_device_future


B = Binding(1, 2, 3, 0, 4, 5, "group", "spec", "managed-epoch", 2)
KEY = "a" * 32
CAP = "b" * 32
NATIVE = "scheduler-internal-1"
TOKENS = list(range(16))


def _child(peer, role, rank, inbox, reply):
    actor = PrivateRole(peer, B, role=role, rank=rank, deadline=4)
    reply.put(os.getpid())
    try:
        while True:
            op, args = inbox.get()
            if op == "stop":
                return
            try:
                if op == "device":
                    native, metadata, value, event = args
                    claim = actor.authorized_retrieve(native, metadata)

                    class NativeDeviceFixture:
                        event_ = object() if event else None

                        def result(self):
                            return value

                    future = observe_device_future(
                        NativeDeviceFixture(),
                        NativeDeviceFixture,
                        attempt=claim.attempt,
                        binding=B,
                        native_id=native,
                        rank=rank,
                        tokens=claim.tokens,
                        record=actor.record_readback,
                    )
                    result = future.result()
                elif op == "release_native":

                    class Adapter:
                        def free_lookup_locks(self, **kwargs):
                            self.plan = kwargs

                    adapter = Adapter()
                    actor.release_unclaimed(args[0], adapter)
                    result = adapter.plan
                elif role == "frontend" and op in ("await_pin", "readbacks"):
                    result = asyncio.run(getattr(actor, op)(*args))
                    if op == "await_pin" and result is not None:
                        result = asdict(result)
                    elif op == "readbacks":
                        result = [asdict(value) for value in result]
                else:
                    result = actor.call(op, *args)
                reply.put((True, result))
            except Exception as exc:
                reply.put((False, type(exc).__name__))
    finally:
        actor.close()


@contextmanager
def cohort():
    launcher = mp.get_context("spawn")
    broker = PrivateBroker(B, deadline=1.2)
    modes = {
        "frontend": ("frontend", None),
        "scheduler": ("scheduler", None),
        "rank0": ("rank", 0),
        "rank1": ("rank", 1),
    }
    processes = {}
    peers = {name: broker.role_peer(*role) for name, role in modes.items()}
    broker.start()
    try:
        for name, mode in modes.items():
            q1, q2 = launcher.Queue(), launcher.Queue()
            proc = launcher.Process(target=_child, args=(peers[name], *mode, q1, q2))
            proc.start()
            peers[
                name
            ].close()  # parent must not accidentally keep child's endpoint alive
            processes[name] = proc, q1, q2
        pids = [actor[2].get(timeout=8) for actor in processes.values()]
        assert len(set(pids)) == 4 and os.getpid() not in pids
        yield broker, processes
    finally:
        for peer in peers.values():
            peer.close()
        for proc, inbox, _ in processes.values():
            if proc.is_alive():
                inbox.put(("stop", []))
        for proc, inbox, reply in processes.values():
            proc.join(timeout=3)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=3)
            inbox.close()
            reply.close()
        broker.close()


def send(processes, role, op, *args):
    _, inbox, _ = processes[role]
    inbox.put((op, args))


def get(processes, role, ok=True):
    status, data = processes[role][2].get(timeout=8)
    assert status is ok, (role, data)
    return data


def call(processes, role, op, *args, ok=True):
    send(processes, role, op, *args)
    return get(processes, role, ok)


def pinned(processes):
    call(processes, "frontend", "enroll", KEY, CAP, TOKENS)
    assert call(processes, "scheduler", "bind_native", CAP, NATIVE, TOKENS, 0)
    metadata = call(processes, "scheduler", "tracker_metadata", NATIVE)
    assert metadata == {EPOCH: B.epoch, ATTEMPT: KEY, CAPABILITY: CAP}
    call(
        processes,
        "scheduler",
        "submitted",
        NATIVE,
        {"packed_token_ids": bytes(TOKENS), "start": 0, "request_configs": metadata},
    )
    call(processes, "scheduler", "pinned", NATIVE, 8)
    assert call(processes, "frontend", "await_pin", KEY, CAP, NATIVE) == {
        "native_id": NATIVE,
        "tokens": 8,
    }
    return metadata


def test_spawned_native_roles_and_actual_future_observation():
    with cohort() as (_, processes):
        metadata = pinned(processes)
        call(processes, "frontend", "claim", KEY, CAP, NATIVE)
        assert call(processes, "scheduler", "claimed", NATIVE)
        # A role string inside a message cannot change its inherited capability.
        call(processes, "rank0", "claim", KEY, CAP, NATIVE, ok=False)
        call(processes, "frontend", "record_readback", {}, ok=False)
        call(
            processes,
            "rank0",
            "record_readback",
            dict(
                rank=1,
                attempt=KEY,
                native_id=NATIVE,
                epoch=B.epoch,
                tokens=8,
                device_completed=True,
                succeeded=True,
            ),
            ok=False,
        )
        call(processes, "rank0", "device", NATIVE, metadata, True, True)
        call(processes, "rank1", "device", NATIVE, metadata, False, True)
        call(processes, "frontend", "readbacks", KEY, NATIVE, ok=False)
        send(processes, "frontend", "readbacks", KEY, NATIVE)
        call(processes, "rank1", "device", NATIVE, metadata, True, True)
        receipts = get(processes, "frontend")
        assert {r["rank"] for r in receipts} == {0, 1}
        assert all(r["native_id"] == NATIVE and r["tokens"] == 8 for r in receipts)
        call(processes, "frontend", "fence", KEY, CAP)
        call(processes, "scheduler", "finished", NATIVE)
        assert call(processes, "frontend", "released", KEY, CAP) is None


def test_unclaimed_abort_requires_native_scheduler_release_confirmation():
    with cohort() as (_, processes):
        pinned(processes)
        assert call(processes, "frontend", "fence", KEY, CAP) == NATIVE
        assert not call(processes, "scheduler", "claimed", NATIVE)
        call(processes, "scheduler", "finished", NATIVE, ok=False)
        plan = call(processes, "scheduler", "release_plan", NATIVE)
        assert plan["end"] == 8 and plan["packed_token_ids"] == bytes(TOKENS)
        send(processes, "frontend", "released", KEY, CAP)
        assert call(processes, "scheduler", "release_native", NATIVE) == plan
        call(processes, "scheduler", "finished", NATIVE)
        assert get(processes, "frontend") is None


def test_abrupt_rank_exit_invalidates_cohort_and_no_success_ack():
    with cohort() as (broker, processes):
        metadata = pinned(processes)
        call(processes, "frontend", "claim", KEY, CAP, NATIVE)
        call(processes, "rank0", "device", NATIVE, metadata, True, True)
        send(processes, "frontend", "readbacks", KEY, NATIVE)
        dead = processes["rank1"][0]
        dead.terminate()
        dead.join(timeout=8)
        deadline = monotonic() + 2
        while not broker._broken.is_set() and monotonic() < deadline:
            sleep(0.01)
        assert broker._broken.is_set()
        get(processes, "frontend", ok=False)
        call(processes, "frontend", "released", KEY, CAP, ok=False)
        call(processes, "scheduler", "finished", NATIVE, ok=False)


def test_cannot_start_incomplete_cohort_or_register_duplicate():
    broker = PrivateBroker(B)
    peer = broker.role_peer("frontend")
    try:
        with pytest.raises(ValueError):
            broker.role_peer("frontend")
        with pytest.raises(ValueError):
            broker.role_peer("rank", 2)
        with pytest.raises(ValueError):
            broker.start()
    finally:
        peer.close()
        broker.close()
