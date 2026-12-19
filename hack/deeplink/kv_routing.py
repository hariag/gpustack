"""Experimental single-tenant, text-only Prefill affinity seam.

The sidecar caller is the trusted deployment owner, not an HTTP client.
No HTTP endpoint or CLI flag activates this adapter. The owner must provide
an internal canonical renderer and authenticated, per-Prefill residency feeds.
"""

import asyncio
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol

from kv_residency import KVScope, PrefillKVResidency, _tokens_ok, choose_prefill

_MAX_RENDER_TEXT = 65536
_COMMON = frozenset(
    ("model", "stream", "max_tokens", "max_completion_tokens", "temperature", "top_p")
)


@dataclass(frozen=True)
class CanonicalPrompt:
    renderer_fingerprint: str
    token_ids: tuple[int, ...] = field(repr=False)


class CanonicalRenderer(Protocol):
    async def __call__(self, path: str, payload: dict) -> CanonicalPrompt | None:
        """Return canonical engine IDs, or None if exact parity is unverified."""


def _eligible(path: str, data: dict) -> bool:
    if any(
        type(data[key]) not in (str, bool, int, float, type(None))
        for key in data.keys() & _COMMON
    ):
        return False
    if path == "/v1/completions":
        prompt = data.get("prompt")
        return (
            data.keys() <= _COMMON | {"prompt"}
            and type(prompt) is str
            and 0 < len(prompt) <= _MAX_RENDER_TEXT
        )
    if path != "/v1/chat/completions" or not data.keys() <= _COMMON | {"messages"}:
        return False
    messages = data.get("messages")
    return (
        type(messages) is list
        and 0 < len(messages) <= 128
        and all(
            type(message) is dict
            and message.keys() == {"role", "content"}
            and message["role"] in ("system", "user", "assistant")
            and type(message["content"]) is str
            for message in messages
        )
        and sum(len(message["content"]) for message in messages) <= _MAX_RENDER_TEXT
    )


class PrefillRouting:
    """Canonical render budget and scoped policy, independent of Decode."""

    def __init__(
        self,
        scope: KVScope,
        renderer: CanonicalRenderer,
        feeds: Mapping[str, PrefillKVResidency],
        *,
        render_timeout: float = 0.05,
        max_pending_renders: int = 16,
    ) -> None:
        if not 0 < render_timeout <= 0.25 or not 0 < max_pending_renders <= 128:
            raise ValueError("Invalid Prefill renderer budget")
        self._scope = scope
        self._renderer = renderer
        self._feeds = MappingProxyType(dict(feeds))
        self._timeout = render_timeout
        self._cap = max_pending_renders
        self._pending: set[asyncio.Task] = set()

    @property
    def worker_urls(self) -> frozenset[str]:
        return frozenset(self._feeds)

    def invalidate(self, worker_url: str) -> None:
        if worker_url in self._feeds:
            self._feeds[worker_url].invalidate()

    def _render_finished(self, task: asyncio.Task) -> None:
        self._pending.discard(task)
        if not task.cancelled():
            task.exception()  # Discard internal errors; never log request content.

    async def _render(self, path: str, payload: dict) -> CanonicalPrompt | None:
        if len(self._pending) >= self._cap:
            return None

        async def render() -> CanonicalPrompt | None:
            return await self._renderer(path, payload)

        task = asyncio.create_task(render())
        self._pending.add(task)
        task.add_done_callback(self._render_finished)
        try:
            # Isolate failures in the optional renderer; caller cancellation
            # is a BaseException and must not be swallowed here.
            with suppress(Exception):
                done, _ = await asyncio.wait({task}, timeout=self._timeout)
                if not done or task.cancelled():
                    return None
                return task.result()
            return None
        finally:
            if not task.done():
                task.cancel()

    async def prepare(
        self, path: str, data: dict
    ) -> tuple[dict, CanonicalPrompt | None]:
        """Only render authorized basic text; never consume client route metadata."""
        if not _eligible(path, data):
            return data, None
        request = {**data, "cache_salt": self._scope.cache_salt}
        # Isolate the original request from renderer mutations. Text-only
        # admission guarantees no user-controlled nested fields besides messages.
        render_payload = request.copy()
        if "messages" in request:
            render_payload["messages"] = [
                message.copy() for message in request["messages"]
            ]
        result = await self._render(path, render_payload)
        if (
            type(result) is not CanonicalPrompt
            or result.renderer_fingerprint != self._scope.renderer_fingerprint
            or type(result.token_ids) is not tuple
            or not result.token_ids
            or not _tokens_ok(result.token_ids)
        ):
            return data, None
        return request, result

    def choose(self, canonical: CanonicalPrompt, workers: list[str]) -> str | None:
        """Prefer a unique positive hit among currently healthy Prefills."""
        if canonical.renderer_fingerprint != self._scope.renderer_fingerprint:
            return None
        return choose_prefill(
            self._scope,
            canonical.token_ids,
            {url: self._feeds[url] for url in workers if url in self._feeds},
        )
