"""Opt-in owner admission for the native, already authorized inference path.

No production worker implementation is installed by this module. A deployment
must explicitly supply the owner lifecycle through the trusted app container.
"""

import asyncio
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Protocol
from uuid import uuid4


@dataclass(frozen=True)
class Member:
    instance_id: int
    worker_id: int
    worker_uuid: str
    system_principal_id: int
    pid: int
    restart: int
    role: str


@dataclass(frozen=True)
class Deployment:
    principal_id: int
    user_id: int
    route_id: int
    model_id: int
    model_name: str
    group_id: str
    spec_digest: str
    router: Member
    prefill: tuple[Member, ...]
    decode: tuple[Member, ...]


@dataclass(frozen=True)
class Admission:
    deployment: Deployment
    attempt: str
    token_ids: tuple[int, ...]
    max_tokens: int


@dataclass(frozen=True)
class Lease:
    version: int
    request: Admission
    member: Member
    owner_epoch: str
    native_id: str
    reservation: str
    tokens: int


@dataclass(frozen=True)
class Readback:
    version: int
    attempt: str
    member: Member
    owner_epoch: str
    native_id: str
    reservation: str
    tokens: int


@dataclass(frozen=True)
class PrefillResult:
    retrieve: Readback
    transport_handle: (
        Any  # Independent, authenticated P/D transport checks still apply.
    )


class CacheUnavailable(Exception):
    """Expected pre-dispatch unavailability, after partial resources are released."""


class CacheRetrieveUnconfirmed(Exception):
    """Do not replay the request unguarded after starting retained Prefill."""


class RetainedPrefill(Protocol):
    lease: Lease

    async def resume(self) -> PrefillResult:
        """Continue the original scheduler-native request, without a second lookup."""


class OwnerBackend(Protocol):
    def hold(
        self, request: Admission
    ) -> AbstractAsyncContextManager[RetainedPrefill | None]:
        """Bind worker-backed leases to this cohort. Cancel/release on rejected exit.

        Cancellation during entry also must abort and reclaim partial work. Return
        or raise CacheUnavailable only after positively confirming release or
        fencing it. Successful exit after resume must release transient material.
        """

    async def current(self, lease: Lease) -> bool:
        """Trusted live check of DB binding and owner engine epoch; not a health ping."""

    async def decode(self, request: Admission, stage: PrefillResult) -> Any:
        """Return the normal existing worker response tuple after verified transport."""


def member_for(deployment_instance, worker) -> Member | None:
    """Project existing deployment/Worker rows; never accept caller-defined IDs."""
    if (
        worker is None
        or worker.deleted_at is not None
        or worker.unreachable
        or worker.state != "ready"
        or deployment_instance.state != "running"
        or deployment_instance.draining_since is not None
        or deployment_instance.deleted_at is not None
        or worker.id != deployment_instance.worker_id
        or worker.cluster_id != deployment_instance.cluster_id
        or worker.owner_principal_id != deployment_instance.owner_principal_id
        or not worker.worker_uuid
        or not worker.system_principal_id
        or not deployment_instance.pid
        or deployment_instance.restart_count is None
        or deployment_instance.restart_count < 0
    ):
        return None
    return Member(
        deployment_instance.id,
        worker.id,
        worker.worker_uuid,
        worker.system_principal_id,
        deployment_instance.pid,
        deployment_instance.restart_count,
        deployment_instance.role,
    )


def authorized_deployment(
    org,
    user,
    route,
    model,
    router,
    candidates,
    *,
    worker_for,
) -> Deployment | None:
    scope = org.current_principal_id
    if (
        scope is None
        or org.org_role
        is None  # Includes personal or platform "All"; intentionally not supported.
        or org.user.id != user.id
        or route is None
        or route.owner_principal_id != scope
        or model.owner_principal_id != scope
        or router.owner_principal_id != scope
        or router.model_id != model.id
        or router.role != "router"
        or not router.group_id
        or not router.spec_digest
    ):
        return None
    router_ref = member_for(router, worker_for(router.worker_id))
    if router_ref is None:
        return None
    prefill, decode = [], []
    seen = {router.id}
    for instance in candidates:
        if (
            instance.id in seen
            or instance.owner_principal_id != scope
            or instance.model_id != model.id
            or instance.model_name != router.model_name
            or instance.cluster_id != router.cluster_id
            or instance.group_id != router.group_id
            or instance.spec_digest != router.spec_digest
            or instance.role not in ("prefill", "decode")
        ):
            continue
        member = member_for(instance, worker_for(instance.worker_id))
        if member is not None:
            seen.add(instance.id)
            (prefill if instance.role == "prefill" else decode).append(member)
    if not prefill or not decode:
        return None
    return Deployment(
        scope,
        user.id,
        route.id,
        model.id,
        router.model_name,
        router.group_id,
        router.spec_digest,
        router_ref,
        tuple(prefill),
        tuple(decode),
    )


@dataclass(frozen=True)
class PrefillAdmissionAdapter:
    backend: OwnerBackend
    enabled: bool = False
    timeout: float = 3.0

    def request(self, deployment: Deployment | None, raw_body: Any) -> Admission | None:
        if not self.enabled or deployment is None or not isinstance(raw_body, dict):
            return None
        # Only unbatched token-ID completions with exact supported sampling
        # are eligible. Other semantics go to the original backend intact.
        if set(raw_body) - {"prompt", "model", "max_tokens", "temperature", "stream"}:
            return None
        tokens, maximum = raw_body.get("prompt"), raw_body.get("max_tokens")
        if (
            type(tokens) is not list
            or not 1 <= len(tokens) <= 65536
            or not all(type(t) is int and 0 <= t < 2**31 for t in tokens)
            or type(maximum) is not int
            or maximum <= 0
            or raw_body.get("temperature") != 0
            or raw_body.get("stream", False) is not False
        ):
            return None
        return Admission(deployment, uuid4().hex, tuple(tokens), maximum)

    async def send(
        self, request: Admission | None, fallback: Callable[[], Awaitable]
    ) -> Any:
        if not self.enabled or request is None:
            return await fallback()
        async with AsyncExitStack() as stack:
            # Provider implements bounded attempt cancellation before raising
            # CacheUnavailable; an ambiguous cancel must propagate as failure.
            try:
                held = await asyncio.wait_for(
                    stack.enter_async_context(self.backend.hold(request)), self.timeout
                )
            except CacheUnavailable:
                held = None
            if held is None:
                await stack.aclose()
                return await fallback()
            lease = held.lease
            if (
                type(lease.version) is not int
                or lease.version != 1
                or lease.request != request
                or lease.member not in request.deployment.prefill
                or not all(
                    type(v) is str and v
                    for v in (lease.owner_epoch, lease.native_id, lease.reservation)
                )
                or type(lease.tokens) is not int
                or not 0 < lease.tokens <= len(request.token_ids)
                or not await asyncio.wait_for(self.backend.current(lease), self.timeout)
            ):
                await stack.aclose()
                return await fallback()
            stage = await held.resume()
            r = stage.retrieve
            if (
                type(r.version) is not int
                or r.version != 1
                or r.attempt != request.attempt
                or r.member != lease.member
                or r.owner_epoch != lease.owner_epoch
                or r.native_id != lease.native_id
                or r.reservation != lease.reservation
                or type(r.tokens) is not int
                or not 0 < r.tokens <= lease.tokens
                or not await asyncio.wait_for(self.backend.current(lease), self.timeout)
            ):
                raise CacheRetrieveUnconfirmed(
                    "Guarded Prefill retrieve was not confirmed"
                )
            return await self.backend.decode(request, stage)
