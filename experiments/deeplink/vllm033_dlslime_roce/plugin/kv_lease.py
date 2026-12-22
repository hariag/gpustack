"""Once-only immutable offer handoff, independent of vLLM and RDMA lifetimes."""
from dataclasses import dataclass
from secrets import token_hex
from threading import Lock
from time import monotonic_ns

from kv_wire import Offer, need

_BOOT_LIMIT = 128 * (1 << 20)

@dataclass
class _Entry:
    offer: Offer
    payload: bytes
    deadline: int
    claim: str | None = None
    cancelled: bool = False

class LeaseBook:
    """A claimed payload remains owned until transport completion/reap, even on cancel."""
    def __init__(self, clock=monotonic_ns, limit_bytes=_BOOT_LIMIT):
        self._clock = clock
        self._limit = limit_bytes
        self._items = {}
        self._closed = {}
        self._bytes = 0
        self._lock = Lock()

    def publish(self, offer, payload, ttl_ns):
        need(isinstance(offer, Offer), "wrong offer")
        need(type(ttl_ns) is int and 0 < ttl_ns <= 30_000_000_000, "bad ttl")
        need(type(payload) is bytes, "lease data must be immutable")
        offer.verify_payload(payload)
        with self._lock:
            self._sweep_locked()
            need(offer.attempt not in self._items and offer.attempt not in self._closed, "attempt already exists or closed")
            need(len(self._items) + len(self._closed) < 1024, "attempt index limit")
            need(self._bytes + len(payload) <= self._limit, "source memory limit")
            self._items[offer.attempt] = _Entry(offer, payload, self._clock() + ttl_ns)
            self._bytes += len(payload)

    def claim(self, expected):
        with self._lock:
            self._sweep_locked()
            entry = self._items.get(expected.attempt)
            need(entry is not None and entry.offer == expected, "lease does not match")
            need(not entry.cancelled and entry.claim is None, "lease already consumed")
            entry.claim = token_hex(16)
            return entry.claim, entry.payload

    def cancel(self, attempt):
        with self._lock:
            self._sweep_locked()
            entry = self._items.get(attempt)
            if entry is None:
                return False
            entry.cancelled = True
            if entry.claim is None:
                self._remove(attempt)
            return True

    def finish_transport(self, attempt, claim):
        with self._lock:
            entry = self._items.get(attempt)
            need(entry is not None and entry.claim is not None and entry.claim == claim, "wrong handoff owner")
            self._remove(attempt)
            return not entry.cancelled and self._clock() < entry.deadline

    def sweep(self):
        with self._lock:
            self._sweep_locked()
            return self._bytes

    def _sweep_locked(self):
        now = self._clock()
        for attempt, deadline in tuple(self._closed.items()):
            if deadline <= now:
                self._closed.pop(attempt)
        for attempt, item in tuple(self._items.items()):
            if item.deadline <= now:
                item.cancelled = True
                if item.claim is None:
                    self._remove(attempt)

    def _remove(self, attempt):
        entry = self._items.pop(attempt)
        self._bytes -= len(entry.payload)
        if self._clock() < entry.deadline:
            self._closed[attempt] = entry.deadline
