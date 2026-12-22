"""Trusted in-process connector control, for a single local executor.

vLLM's default multiprocess executor cannot share this object. A private
process transport implementing the same methods is required in that mode.
"""

import asyncio
from dataclasses import dataclass, field
from threading import RLock

from gpustack.prefill_owner_runtime import NativePin, NativeReadback, OwnerRuntimeError


EPOCH = "dot.owner_epoch"
ATTEMPT = "dot.owner_attempt"
CAPABILITY = "dot.owner_capability"


@dataclass
class _Entry:
    attempt: str
    capability: str
    token_ids: tuple[int, ...]
    native_id: str | None = None
    submitted: bool = False
    lookup_args: dict | None = None
    tokens: int | None = None
    claimed: bool = False
    fenced: bool = False
    finished: bool = False
    readbacks: dict[int, NativeReadback] = field(default_factory=dict)


class LocalEngineControl:
    def __init__(self, binding, *, deadline=5):
        self.binding = binding
        self.deadline = deadline
        self._attempts = {}
        self._capabilities = {}
        self._native = {}
        self._lock = RLock()
        self._invalid = False

    def invalidate(self):
        with self._lock:
            self._invalid = True
            for row in self._attempts.values():
                row.fenced = True

    def _cohort_alive(self):
        if self._invalid:
            raise OwnerRuntimeError("native process cohort disconnected")

    async def _until(self, callback):
        async def poll():
            while True:
                result = callback()
                if result is not None:
                    return result
                await asyncio.sleep(0.005)

        return await asyncio.wait_for(poll(), self.deadline)

    async def enroll(self, attempt, capability, token_ids):
        with self._lock:
            self._cohort_alive()
            if attempt in self._attempts or capability in self._capabilities:
                raise OwnerRuntimeError("duplicate native enrollment")
            row = _Entry(attempt, capability, token_ids)
            self._attempts[attempt] = self._capabilities[capability] = row

    def bind_native(self, capability, native_id, tokens, computed):
        with self._lock:
            if type(capability) is not str or capability not in self._capabilities:
                return True  # A public input cannot manufacture managed enrollment.
            row = self._capabilities[capability]
            bind_ok = tokens == row.token_ids and (
                row.native_id == native_id or (row.native_id is None and computed == 0)
            )
            if not bind_ok or (
                native_id in self._native and self._native[native_id] is not row
            ):
                raise OwnerRuntimeError("native scheduler binding changed")
            self._native[native_id] = row
            row.native_id = native_id
            return not row.fenced

    def for_native(self, native_id):
        with self._lock:
            return self._native.get(native_id)

    def tracker_metadata(self, native_id):
        with self._lock:
            row = self._native.get(native_id)
            if row is None:
                return {}
            return {
                EPOCH: self.binding.epoch,
                ATTEMPT: row.attempt,
                CAPABILITY: row.capability,
            }

    def submitted(self, native_id, args):
        with self._lock:
            row = self._native[native_id]
            if row.submitted or "packed_token_ids" not in args or args.get("start", 0):
                raise OwnerRuntimeError("native lookup restarted or unsupported range")
            row.lookup_args = args.copy()
            row.submitted = True

    def pinned(self, native_id, tokens):
        with self._lock:
            row = self._native[native_id]
            if row.tokens is None:
                if (
                    not row.submitted
                    or type(tokens) is not int
                    or not 0 <= tokens <= len(row.token_ids)
                ):
                    raise OwnerRuntimeError("invalid native lookup result")
                row.tokens = tokens
            elif row.tokens != tokens:
                raise OwnerRuntimeError("native pin changed during admission")

    def _same(self, attempt, capability, native_id=None):
        self._cohort_alive()
        row = self._attempts.get(attempt)
        if (
            row is None
            or row.capability != capability
            or (native_id is not None and row.native_id != native_id)
        ):
            raise OwnerRuntimeError("native owner identity did not match")
        return row

    async def await_pin(self, attempt, capability, collector_native_id):
        def read():
            with self._lock:
                row = self._same(attempt, capability)
                if row.fenced:
                    raise OwnerRuntimeError("native attempt was fenced")
                if row.native_id is not None and row.native_id != collector_native_id:
                    raise OwnerRuntimeError("different scheduler-native request")
                return (row.tokens,) if row.tokens is not None else None

        (tokens,) = await self._until(read)
        return NativePin(collector_native_id, tokens) if tokens else None

    async def claim(self, attempt, capability, native_id):
        with self._lock:
            row = self._same(attempt, capability, native_id)
            if row.fenced or row.claimed or not row.tokens:
                raise OwnerRuntimeError("native attempt is not claimable")
            row.claimed = True

    def claimed(self, native_id):
        with self._lock:
            row = self._native.get(native_id)
            return bool(row and row.claimed and not row.fenced)

    def authorized_retrieve(self, native_id, configs):
        with self._lock:
            row = self._native.get(native_id)
            if row is None:
                return None
            if (
                not row.claimed
                or row.fenced
                or not configs
                or any(
                    configs.get(k) != v
                    for k, v in self.tracker_metadata(native_id).items()
                )
            ):
                raise OwnerRuntimeError("native retrieve metadata not authorized")
            return row

    def record_readback(self, shard):
        with self._lock:
            row = self._native.get(shard.native_id)
            if row is None or row.fenced or not row.claimed:
                return
            if self.binding.epoch != shard.epoch or row.attempt != shard.attempt:
                raise OwnerRuntimeError("stale native device result")
            if shard.rank in row.readbacks:
                raise OwnerRuntimeError("duplicate native device rank")
            row.readbacks[shard.rank] = shard

    async def readbacks(self, attempt, native_id):
        def read():
            with self._lock:
                row = self._native.get(native_id)
                if row is None or row.fenced or row.attempt != attempt:
                    raise OwnerRuntimeError("device readback identity changed")
                if len(row.readbacks) == self.binding.ranks:
                    return tuple(row.readbacks.values())

        return await self._until(read)

    async def fence(self, attempt, capability):
        with self._lock:
            row = self._same(attempt, capability)
            row.fenced = True
            return row.native_id

    def unclaimed_release_plan(self, native_id):
        with self._lock:
            row = self._native.get(native_id)
            if row is None or row.claimed or not row.tokens:
                return None
            args = row.lookup_args
            return dict(
                packed_token_ids=args["packed_token_ids"],
                start=0,
                end=row.tokens,
                request_id=native_id,
                cache_salt=args.get("cache_salt", ""),
                request_configs=args.get("request_configs"),
            )

    def unclaimed_release_done(self, native_id):
        with self._lock:
            if self.unclaimed_release_plan(native_id) is None:
                raise OwnerRuntimeError("no unclaimed native release is pending")
            self._native[native_id].tokens = 0

    def release_unclaimed(self, native_id, adapter):
        args = self.unclaimed_release_plan(native_id)
        if args is not None:
            adapter.free_lookup_locks(**args)
            self.unclaimed_release_done(native_id)

    def finished(self, native_id):
        with self._lock:
            row = self._native.get(native_id)
            if row is not None:
                if not row.claimed and row.tokens:
                    raise OwnerRuntimeError("unclaimed native pin was not released")
                row.finished = True

    async def released(self, attempt, capability):
        def read():
            with self._lock:
                row = self._same(attempt, capability)
                # No native ID is not cleanup proof: AsyncLLM accepted enqueue
                # may not have reached the scheduler/connector yet.
                if not row.finished:
                    return None
                del self._attempts[attempt]
                del self._capabilities[capability]
                del self._native[row.native_id]
                return True

        await self._until(read)
