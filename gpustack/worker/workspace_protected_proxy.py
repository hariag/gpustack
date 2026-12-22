"""Internal-only protected calls on the existing authenticated Worker proxy."""

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from hmac import compare_digest
from typing import Awaitable, Callable, Hashable
from uuid import UUID

import aiohttp
from fastapi import Request
from fastapi.responses import Response

from gpustack.api.exceptions import ServiceUnavailableException
from gpustack.utils.model_instance_workers import ModelInstanceEndpoint
from gpustack.worker.workspace_launch_observation import trace_workspace_launch
from gpustack.worker.workspace_proxy_fence import (
    WorkspaceProxyFence,
    WorkspaceProxyTarget,
    protected_model_headers,
)

_ATTEMPT_HEADER = "x-gpustack-protected-attempt"
_LIMIT = 128 * 1024


@dataclass(frozen=True)
class PreparedWorkerCall:
    expected: WorkspaceProxyTarget
    attempt_id: UUID
    request_id: UUID
    launch: Hashable
    expires_at: datetime
    body_hash: bytes


class WorkspaceProtectedProxy:
    """Optional pilot dependency. Preparation is private; HTTP cannot add calls."""

    def __init__(
        self,
        *,
        fence: WorkspaceProxyFence,
        observe: Callable[[WorkspaceProxyTarget], Awaitable[Hashable | None]],
        trace_launch: bool = False,
    ) -> None:
        self._fence = fence
        self._observe = observe
        self._trace_launch = trace_launch is True
        self._prepared: dict[UUID, PreparedWorkerCall] = {}
        self._spent: dict[UUID, datetime] = {}

    async def observe_candidate_launch(
        self,
        endpoint: ModelInstanceEndpoint,
        *,
        expected: WorkspaceProxyTarget,
        attempt_id: UUID,
    ) -> Hashable | None:
        passed = self._fence.fence(endpoint, expected=expected, attempt_id=attempt_id)
        if not self._trace_launch:
            return await self._observe(expected) if passed else None
        with trace_workspace_launch(
            attempt_id,
            fence_passed=passed,
            epoch_matches=(
                endpoint.restart_count is not None
                and endpoint.restart_count == expected.restart_count
            ),
            tuple_matches=(
                expected == self._fence.target
                and endpoint.model_id == expected.model_id
                and endpoint.instance_id == expected.instance_id
                and endpoint.worker_id == expected.worker_id
            ),
        ):
            return await self._observe(expected) if passed else None

    def remember(self, call: PreparedWorkerCall) -> bool:
        now = datetime.now(timezone.utc)
        self._prepared = {
            key: value
            for key, value in self._prepared.items()
            if value.expires_at > now
        }
        self._spent = {
            key: expires for key, expires in self._spent.items() if expires > now
        }
        if (
            not self._fence.enabled
            or call.expected != self._fence.target
            or call.expires_at <= now
            or len(self._prepared) + len(self._spent) >= 32
            or call.attempt_id in self._prepared
            or call.attempt_id in self._spent
        ):
            return False
        self._prepared[call.attempt_id] = call
        return True

    async def forward(
        self,
        request: Request,
        endpoint: ModelInstanceEndpoint,
        *,
        model_url: str,
        client: aiohttp.ClientSession,
    ) -> Response:
        """Run one bounded terminal call, or deny. Never fall back on a miss."""
        expected_auth = "Bearer " + (request.app.state.token or "")
        current_auth = request.headers.get("authorization", "")
        if not request.app.state.token or not compare_digest(
            current_auth.encode(), expected_auth.encode()
        ):
            raise _unavailable()
        try:
            key = UUID(request.headers.get(_ATTEMPT_HEADER, ""))
        except ValueError:
            raise _unavailable() from None
        call = self._prepared.pop(key, None)
        if call is not None:
            self._spent[key] = call.expires_at
        if (
            call is None
            or call.expires_at <= datetime.now(timezone.utc)
            or not self._fence.fence(
                endpoint, expected=call.expected, attempt_id=call.attempt_id
            )
            or await self._observe(call.expected) != call.launch
        ):
            raise _unavailable()
        body = await _bounded(request.stream())
        if not compare_digest(sha256(body).digest(), call.body_hash):
            raise _unavailable()
        headers = protected_model_headers(request.headers, request_id=call.request_id)
        # Use internally observed framing rather than repeating untrusted length.
        headers["content-length"] = str(len(body))
        async with client.post(
            model_url,
            data=body,
            headers=headers,
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as upstream:
            if upstream.status != 200 or upstream.content_type != "application/json":
                raise _unavailable()
            payload = await _bounded(upstream.content.iter_chunked(8192))
        if await self._observe(call.expected) != call.launch:
            raise _unavailable()
        return Response(
            payload,
            status_code=200,
            media_type="application/json",
            headers={"x-gpustack-completed-attempt": str(call.attempt_id)},
        )


def has_workspace_protected_attempt(request: Request) -> bool:
    return _ATTEMPT_HEADER in request.headers


async def _bounded(chunks) -> bytes:
    content = bytearray()
    async for chunk in chunks:
        if len(content) + len(chunk) > _LIMIT:
            raise _unavailable()
        content.extend(chunk)
    return bytes(content)


def _unavailable() -> ServiceUnavailableException:
    return ServiceUnavailableException(
        message="Protected inference request cannot be completed",
        is_openai_exception=True,
    )
