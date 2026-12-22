"""Opt-in Worker-owned admission to an installed local native engine lifecycle."""

import asyncio
from dataclasses import dataclass
from time import monotonic
from typing import Any, Protocol
from uuid import uuid4


@dataclass(frozen=True)
class Binding:
    instance_id: int
    worker_id: int
    pid: int
    restart: int
    owner_principal_id: int
    model_id: int
    group: str
    spec: str
    epoch: str
    ranks: int

    def matches(self, command):
        return all(
            getattr(self, key) == getattr(command, key)
            for key in (
                "worker_id",
                "pid",
                "restart",
                "owner_principal_id",
                "model_id",
                "group",
                "spec",
            )
        )


@dataclass(frozen=True)
class NativePin:
    native_id: str
    tokens: int


@dataclass(frozen=True)
class NativeReadback:
    rank: int
    attempt: str
    native_id: str
    epoch: str
    tokens: int
    device_completed: bool
    succeeded: bool


@dataclass(frozen=True)
class NativePrefill:
    readbacks: tuple[NativeReadback, ...]
    transport_handle: Any


class EngineOwner(Protocol):
    async def hold(
        self, attempt: str, token_ids: tuple[int, ...], max_tokens: int
    ) -> NativePin | None:
        """Start one native request; pause it after lookup before computing."""

    async def resume(self, attempt: str, native_id: str) -> NativePrefill:
        """Continue this native request; report actual device completion per rank."""

    async def abort(self, attempt: str) -> None:
        """Fence before awaiting cleanup, including partially started work."""


@dataclass
class _Entry:
    binding: Binding
    engine: EngineOwner
    deadline: float
    state: str
    pin: NativePin | None = None
    reservation: str | None = None
    work: asyncio.Task | None = None
    cleanup: asyncio.Task | None = None


class OwnerRuntimeError(Exception):
    """Fail closed without reporting native internals to ordinary clients."""


class NativeOwnerNotInstalled(OwnerRuntimeError):
    """No backend was installed; no native attempt was admitted."""


def observe_device_future(
    future, device_future_type, *, attempt, binding, native_id, rank, tokens, record
):
    """Adapter for f104320's completion boundary, not for raw RPC futures."""
    if not isinstance(future, device_future_type):
        return future

    class Observation:
        emitted = False

        def __getattr__(self, name):
            return getattr(future, name)

        def result(self, *args, **kwargs):
            value = future.result(*args, **kwargs)
            if value is True and future.event_ is not None and not self.emitted:
                record(
                    NativeReadback(
                        rank,
                        attempt,
                        native_id,
                        binding.epoch,
                        tokens,
                        True,
                        True,
                    )
                )
                self.emitted = True
            return value

    return Observation()


def validate_native_readbacks(attempt, binding, pin, stage):
    ranks, count = set(), None
    for shard in stage.readbacks:
        if (
            type(shard.rank) is not int
            or shard.rank in ranks
            or not 0 <= shard.rank < binding.ranks
            or shard.attempt != attempt
            or shard.native_id != pin.native_id
            or shard.epoch != binding.epoch
            or shard.device_completed is not True
            or shard.succeeded is not True
            or type(shard.tokens) is not int
            or not 0 < shard.tokens <= pin.tokens
            or (count is not None and count != shard.tokens)
        ):
            raise OwnerRuntimeError("native retrieve mismatch")
        ranks.add(shard.rank)
        count = shard.tokens
    if len(ranks) != binding.ranks:
        raise OwnerRuntimeError("incomplete native retrieve ranks")
    return count


class WorkerOwnedPrefillRuntime:
    def __init__(self, *, ttl=12.0, reap_interval=0.5, max_entries=128):
        if ttl <= 0 or reap_interval <= 0 or max_entries < 1:
            raise ValueError("invalid native owner bounds")
        self.ttl, self.interval, self.max_entries = ttl, reap_interval, max_entries
        self._lock = asyncio.Lock()
        self._engines: dict[int, tuple[Binding, EngineOwner]] = {}
        self._entries: dict[tuple[int, str], _Entry] = {}
        self._reaper = None
        self._closed = False

    async def start(self):
        if not self._closed and self._reaper is None:
            self._reaper = asyncio.create_task(self._reap())

    async def register(self, binding: Binding, engine: EngineOwner):
        """Only trusted observed startup code may register a native engine."""
        if (
            not binding.epoch
            or type(binding.ranks) is not int
            or not 1 <= binding.ranks <= 64
        ):
            raise ValueError("native engine identity missing")
        async with self._lock:
            if self._closed or binding.instance_id in self._engines:
                raise OwnerRuntimeError("native owner already exists or is closed")
            self._engines[binding.instance_id] = binding, engine
            await self.start()

    async def unregister(self, binding: Binding):
        async with self._lock:
            current = self._engines.get(binding.instance_id)
            if current is None or current[0] != binding:
                return
            del self._engines[binding.instance_id]
            tasks = [
                self._fence(key, entry)
                for key, entry in self._entries.items()
                if entry.binding == binding and entry.state != "tombstone"
            ]
        await asyncio.shield(asyncio.gather(*tasks))

    def _active(self, entry, c):
        current = self._engines.get(entry.binding.instance_id)
        return (
            not self._closed
            and current is not None
            and current[0] == entry.binding
            and current[1] is entry.engine
            and entry.binding.matches(c)
            and entry.deadline > monotonic()
            and c.lease == entry.reservation
        )

    def _receipt(self, key, entry):
        return dict(
            version=1,
            attempt=key[1],
            owner_epoch=entry.binding.epoch,
            native_id=entry.pin.native_id,
            reservation=entry.reservation,
        )

    async def reserve(self, instance_id, command):
        key = (instance_id, command.attempt)
        async with self._lock:
            current = self._engines.get(instance_id)
            if current is None and not self._closed:
                raise NativeOwnerNotInstalled("native engine hook is not installed")
            if (
                self._closed
                or current is None
                or not current[0].matches(command)
                or key in self._entries
                or len(self._entries) >= self.max_entries
            ):
                raise OwnerRuntimeError("native reservation unavailable")
            binding, engine = current
            entry = _Entry(binding, engine, monotonic() + self.ttl, "holding")
            self._entries[key] = entry
            entry.work = asyncio.create_task(
                engine.hold(key[1], tuple(command.token_ids), command.max_tokens)
            )
        try:
            pin = await asyncio.wait_for(asyncio.shield(entry.work), self.ttl)
            async with self._lock:
                if entry.state != "holding" or not self._active(entry, command):
                    raise OwnerRuntimeError("native reservation lost")
                if pin is not None:
                    if (
                        type(pin.native_id) is not str
                        or not pin.native_id
                        or type(pin.tokens) is not int
                        or not 0 < pin.tokens <= len(command.token_ids)
                    ):
                        raise OwnerRuntimeError("invalid native lookup reservation")
                    entry.pin, entry.reservation, entry.state = pin, uuid4().hex, "held"
                    return self._receipt(key, entry) | {"tokens": pin.tokens}
            await self.release(instance_id, command)
            return {"status": "miss"}
        except BaseException:
            await self._abort(key, entry)
            raise

    async def status(self, instance_id, command):
        key = (instance_id, command.attempt)
        async with self._lock:
            entry = self._entries.get(key)
            if (
                entry is None
                or entry.state not in ("held", "retrieved")
                or not self._active(entry, command)
            ):
                return {"active": False}
            return self._receipt(key, entry) | {"active": True}

    async def resume(self, instance_id, command):
        key = (instance_id, command.attempt)
        async with self._lock:
            entry = self._entries.get(key)
            if (
                entry is None
                or entry.state != "held"
                or not self._active(entry, command)
            ):
                raise OwnerRuntimeError("native reservation not claimable")
            entry.state = "running"
            entry.work = asyncio.create_task(
                entry.engine.resume(key[1], entry.pin.native_id)
            )
            remaining = entry.deadline - monotonic()
        try:
            stage = await asyncio.wait_for(asyncio.shield(entry.work), remaining)
            async with self._lock:
                if entry.state != "running" or not self._active(entry, command):
                    raise OwnerRuntimeError("native owner changed during retrieval")
                count = validate_native_readbacks(
                    key[1], entry.binding, entry.pin, stage
                )
                entry.state = "retrieved"
                return self._receipt(key, entry) | {
                    "tokens": count,
                    "transport_handle": stage.transport_handle,
                }
        except BaseException:
            await self._abort(key, entry)
            raise

    async def release(self, instance_id, command):
        key = (instance_id, command.attempt)
        async with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                current = self._engines.get(instance_id)
                if (
                    current is None
                    or not current[0].matches(command)
                    or len(self._entries) >= self.max_entries
                ):
                    raise OwnerRuntimeError("cannot fence unknown native attempt")
                # The release can arrive before a timed-out reserve. Record a
                # bounded tombstone before positively acknowledging cleanup.
                self._entries[key] = _Entry(
                    *current, monotonic() + self.ttl, "tombstone"
                )
                return {"released": True}
            if not entry.binding.matches(command) or (
                command.lease is not None and command.lease != entry.reservation
            ):
                raise OwnerRuntimeError("cannot release a different native reservation")
            if entry.state == "tombstone":
                return {"released": True}
            task = self._fence(key, entry)
        await asyncio.shield(task)
        return {"released": True}

    async def _abort(self, key, entry):
        async with self._lock:
            if entry.state == "tombstone":
                return
            task = self._fence(key, entry)
        await asyncio.shield(task)

    def _fence(self, key, entry):
        if entry.cleanup is None or (
            entry.cleanup.done() and entry.state != "tombstone"
        ):
            entry.state = "closing"
            entry.cleanup = asyncio.create_task(self._cleanup(key, entry))
        return entry.cleanup

    async def _cleanup(self, key, entry):
        if entry.work is not None and not entry.work.done():
            entry.work.cancel()
        # Cancellation by itself is not evidence that no native lock remains.
        await asyncio.wait_for(entry.engine.abort(key[1]), self.ttl)
        async with self._lock:
            entry.state, entry.pin, entry.work = "tombstone", None, None
            entry.deadline = monotonic() + self.ttl

    async def _reap(self):
        while True:
            await asyncio.sleep(self.interval)
            async with self._lock:
                tasks = []
                for key, entry in list(self._entries.items()):
                    if entry.deadline > monotonic():
                        continue
                    if entry.state == "tombstone":
                        del self._entries[key]
                    else:
                        tasks.append(self._fence(key, entry))
            await asyncio.shield(asyncio.gather(*tasks, return_exceptions=True))

    async def close(self):
        async with self._lock:
            self._closed = True
            self._engines.clear()
            tasks = [
                self._fence(key, entry)
                for key, entry in self._entries.items()
                if entry.state != "tombstone"
            ]
        if self._reaper is not None:
            self._reaper.cancel()
            await asyncio.gather(self._reaper, return_exceptions=True)
        await asyncio.shield(asyncio.gather(*tasks))
