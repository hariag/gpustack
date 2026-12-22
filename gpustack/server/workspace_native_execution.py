"""Coordinate one normal authenticated inference after a concrete worker preparation."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from fastapi import Response

from gpustack.api.exceptions import OpenAIAPIException, ServiceUnavailableException
from gpustack.api.workspace_route_identity import NativeWorkspaceRouteIdentity
from gpustack.api.workspace_target_lookup import select_workspace_local_target
from gpustack.api.workspace_terminal_receipt import ObservedWorkerReply, PilotAttempt
from gpustack.api.workspace_worker_binding import (
    DedicatedPilotPolicy,
    VettedPilotTarget,
    bind_dedicated_workspace_worker,
)
from gpustack.server.db import async_session
from gpustack.server.workspace_native_detail import (
    NativeDetailStatus,
    project_workspace_native_detail,
)
from gpustack.server.workspace_quota_admission import (
    EnforcedChatTokenBound,
    WorkspaceQuotaStatus,
    admit_workspace_chat_quota,
)
from gpustack.server.workspace_quota_dispatch import open_bound_dispatch
from gpustack.server.workspace_quota_settlement import (
    TerminalJournalOutcome,
    journal_workspace_chat_terminal,
)


@dataclass(frozen=True)
class PreparedNativeDispatch:
    attempt: PilotAttempt
    prompt: str
    bound: EnforcedChatTokenBound
    dispatch: Callable[[], Awaitable[ObservedWorkerReply]]


class BoundNativeWorker(Protocol):
    async def prepare(
        self,
        identity: NativeWorkspaceRouteIdentity,
        target: VettedPilotTarget,
        body: dict,
    ) -> PreparedNativeDispatch | None: ...


class NativeWorkspaceExecution:
    """An opt-in coordinator, not a fallback or a way to authorize a request."""

    def __init__(
        self,
        *,
        policy: DedicatedPilotPolicy,
        worker: BoundNativeWorker,
        enabled: bool = False,
    ) -> None:
        self._policy = policy
        self._worker = worker
        self._enabled = enabled

    def protected_review_enabled(self) -> bool:
        return self._enabled is True and self._policy.require_reverse_tunnel is True

    def protected_ingress_enabled(self) -> bool:
        # The private HTTP surface never advertises an in-process fixture
        # adapter as a real authenticated, remote Worker.
        from gpustack.server.workspace_remote_worker import WorkspaceRemoteNativeWorker

        return (
            self.protected_review_enabled()
            and type(self._worker) is WorkspaceRemoteNativeWorker
            and self._worker.protected_ingress_enabled()
        )

    async def protected_target_ready(
        self, identity: NativeWorkspaceRouteIdentity
    ) -> bool:
        if not self.protected_ingress_enabled():
            return False
        target = await self._read_target(identity)
        return target is not None and await self._worker.protected_target_connected(
            target
        )

    async def _read_target(
        self, identity: NativeWorkspaceRouteIdentity
    ) -> VettedPilotTarget | None:
        async with async_session() as session:
            candidate = await select_workspace_local_target(session, identity.decision)
            if candidate is None:
                return None
            return await bind_dedicated_workspace_worker(
                session, candidate, policy=self._policy
            )

    async def execute(
        self,
        identity: NativeWorkspaceRouteIdentity,
        body: dict,
        *,
        stream: bool,
        still_enrolled: Callable[[], bool] | None = None,
    ) -> tuple[Response, int]:
        if (
            not self.protected_review_enabled()
            or (still_enrolled is not None and not still_enrolled())
            or stream is not False
            or type(body) is not dict
        ):
            raise _unavailable()
        target = await self._read_target(identity)
        if target is None or (still_enrolled is not None and not still_enrolled()):
            raise _unavailable()
        try:
            work = await self._worker.prepare(identity, target, body)
        except OSError as exc:
            raise _unavailable() from exc
        if (
            work is None
            or work.attempt.operation_key != identity.operation_id
            or work.attempt.target != target
            or work.bound.attempt is not work.attempt
            or work.bound.worker_payload_digest is None
        ):
            raise _unavailable()

        async def currently_authorized(attempt: PilotAttempt) -> bool:
            fresh = await self._read_target(identity)
            return (
                attempt is work.attempt
                and (still_enrolled is None or still_enrolled())
                and fresh is not None
                and _same_placement(fresh, target)
            )

        admission = await admit_workspace_chat_quota(
            enabled=True,
            attempt=work.attempt,
            prompt=work.prompt,
            bound=work.bound,
            open_session=async_session,
            currently_authorized=currently_authorized,
            now=lambda: datetime.now(timezone.utc),
        )
        await _check_quota_exhaustion(
            admission.status, lambda: currently_authorized(work.attempt)
        )
        args = dict(
            attempt=work.attempt,
            bound=work.bound,
            admission=admission,
            open_session=async_session,
            enabled=True,
        )
        if not await open_bound_dispatch(
            **args, currently_authorized=currently_authorized
        ):
            raise _unavailable()
        if not await currently_authorized(work.attempt):
            raise _unavailable()
        try:
            reply = await work.dispatch()
        except OSError as exc:
            raise _unavailable() from exc
        if (
            await journal_workspace_chat_terminal(**args, reply=reply)
            is not TerminalJournalOutcome.RECORDED
        ):
            raise _unavailable()
        projected = await project_workspace_native_detail(**args)
        if (
            projected.status is not NativeDetailStatus.WRITTEN
            or not await currently_authorized(work.attempt)
        ):
            raise _unavailable()
        if type(projected.detail_id) is not int or projected.detail_id <= 0:
            raise _unavailable()
        return (
            Response(reply.body, status_code=200, media_type="application/json"),
            projected.detail_id,
        )


async def _check_quota_exhaustion(
    status: WorkspaceQuotaStatus, currently_authorized: Callable[[], Awaitable[bool]]
) -> None:
    if status is WorkspaceQuotaStatus.EXHAUSTED:
        if not await currently_authorized():
            raise _unavailable()
        raise OpenAIAPIException(
            429,
            "OrganizationTokenQuotaExhausted",
            "Organization daily token quota exhausted",
        )


def _same_placement(candidate: VettedPilotTarget, enrolled: VettedPilotTarget) -> bool:
    fields = (
        "active_target",
        "model_instance_id",
        "worker_id",
        "worker_principal_id",
        "cluster_id",
        "target_ip",
        "target_port",
        "worker_uuid",
        "reverse_tunnel",
        "restart_count",
    )
    return all(
        getattr(candidate, field) == getattr(enrolled, field) for field in fields
    )


def _unavailable() -> ServiceUnavailableException:
    return ServiceUnavailableException(
        message="Workspace review worker is not available", is_openai_exception=True
    )
