"""Bounded client admission for a reviewed single-flight staged BW150 pair.

This does not raise role-side capacity or establish model/sidecar quiescence.
The caller supplies the authoritative current pair readiness/drain predicate.
"""

import asyncio


class StagedAdmissionRejected(RuntimeError):
    def __init__(self, status_code: int, reason: str):
        super().__init__(status_code, reason)
        self.status_code = status_code

    def __str__(self) -> str:
        return self.args[1]


class IsolatedStagedSingleFlight:
    """At most one executing transaction and three waiting clients."""

    def __init__(self, *, max_clients: int = 4, wait_seconds: float = 12):
        if type(max_clients) is not int or not 1 <= max_clients <= 4:
            raise ValueError("invalid staged admission capacity")
        if type(wait_seconds) not in (int, float) or not 0 < wait_seconds <= 30:
            raise ValueError("invalid staged admission timeout")
        self._max_clients = max_clients
        self._wait_seconds = wait_seconds
        self._clients = 0
        self._slot = asyncio.Lock()

    async def run(self, ready, execute):
        """Wait for a single slot and proven drain; run without changing capacity."""
        if self._clients >= self._max_clients:
            raise StagedAdmissionRejected(429, "Staged request queue full")
        self._clients += 1
        deadline = asyncio.get_running_loop().time() + self._wait_seconds
        acquired = False
        try:
            try:
                async with asyncio.timeout_at(deadline):
                    await self._slot.acquire()
                    acquired = True
                    while not ready():
                        await asyncio.sleep(0.05)
            except TimeoutError:
                raise StagedAdmissionRejected(
                    503 if acquired else 429,
                    (
                        "Staged role drain pending"
                        if acquired
                        else "Staged request queue timeout"
                    ),
                ) from None
            return await execute()
        finally:
            if acquired:
                self._slot.release()
            self._clients -= 1
