"""Unregistered, default-closed bridge for the isolated workspace usage pilot.

No HTTP endpoint issues or accepts the internal grant. No billing, replayed
response, retry, or legacy/enterprise fallback is defined here.
"""

import asyncio
import hmac
import json
import re
import time
from dataclasses import dataclass
from math import isfinite
from typing import Optional
from uuid import UUID, uuid4

from gpustack.api.workspace_browser_stream_response import (
    WorkspaceBrowserStreamResponse,
)
from gpustack.api.workspace_sse_terminal import (
    StreamCompletionReceipt,
    StreamProfile,
    StreamSource,
)
from gpustack.api.workspace_stream_projection import (
    WorkspaceStreamStatus,
    project_workspace_worker_stream,
)
from gpustack.api.workspace_terminal_receipt import PilotAttempt
from gpustack.schemas.model_usage import OperationEnum
from gpustack.server.workspace_usage_journal import (
    EngineEvidence,
    Reservation,
    StreamOutcome,
    UsageAttempt,
    UsageIntent,
)


class WorkspaceUsageNotAdmitted(ValueError):
    """The private pilot may not reserve or dispatch this operation."""


@dataclass(frozen=True, repr=False)
class IssuedWorkspaceOperation:
    """Internal signed intent, not a model/API-key or browser credential."""

    key: UUID
    expires: int
    signature: bytes


def _sealed(key, domain, fields):
    wire = json.dumps(
        fields, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
    return hmac.digest(key, domain + b"\0" + wire, "sha256")


class WorkspaceUsageBridge:
    def __init__(
        self,
        journal,
        *,
        realm: UUID,
        invocation_contract: str,
        grant_key: bytes,
        intent_key: bytes,
        evidence_key: bytes,
        enabled: bool = False,
        db_seconds: float = 2,
        slots: int = 4,
        clock=time.time,
    ):
        keys = grant_key, intent_key, evidence_key
        if not (
            isinstance(realm, UUID)
            and realm.int
            and isinstance(invocation_contract, str)
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", invocation_contract)
            and all(type(k) is bytes and len(k) == 32 and any(k) for k in keys)
            and len(set(keys)) == 3
            and type(db_seconds) in (int, float)
            and isfinite(db_seconds)
            and 0 < db_seconds <= 3
            and type(slots) is int
            and 0 < slots <= 16
        ):
            raise ValueError("invalid isolated workspace usage configuration")
        self._journal = journal
        self._realm = realm
        self._contract = invocation_contract
        self._grant_key, self._intent_key, self._evidence_key = keys
        self._enabled = enabled is True
        self._budget = db_seconds
        self._slots = asyncio.BoundedSemaphore(slots)
        self._clock = clock

    def _intent(self, attempt, model_id, prompt):
        decision = attempt.target.active_target.decision
        if (
            decision.operation is not OperationEnum.CHAT_COMPLETION
            or decision.api_key_id is not None
            or type(decision.consumer_principal_id) is not int
            or not 0 < decision.consumer_principal_id <= 2147483647
            or type(attempt.expected_engine_model) is not str
            or not 0 < len(attempt.expected_engine_model) <= 255
            or attempt.expected_engine_model.strip() != attempt.expected_engine_model
            or any(ord(c) < 32 or ord(c) == 127 for c in attempt.expected_engine_model)
            or type(model_id) is not str
            or not 0 < len(model_id) <= 255
            or model_id.strip() != model_id
            or any(ord(c) < 32 or ord(c) == 127 for c in model_id)
            or type(prompt) is not str
            or not 0 < len(prompt) <= 4096
            or not prompt.strip()
        ):
            raise WorkspaceUsageNotAdmitted("invalid isolated workspace intent")
        request_mac = _sealed(
            self._intent_key,
            b"gpustack-workspace-intent-v1",
            [
                str(self._realm),
                decision.actor_id,
                decision.consumer_principal_id,
                str(attempt.operation_key),
                decision.route.id,
                decision.route.owner_principal_id,
                self._contract,
                model_id,
                attempt.expected_engine_model,
                prompt,
            ],
        )
        return UsageIntent(
            self._realm,
            decision.actor_id,
            decision.consumer_principal_id,
            attempt.operation_key,
            decision.route.id,
            decision.route.owner_principal_id,
            request_mac,
        )

    def _sign_grant(self, intent, expires):
        return _sealed(
            self._grant_key,
            b"gpustack-workspace-grant-v1",
            [
                *intent.key,
                intent.route,
                intent.route_owner,
                intent.request_mac.hex(),
                expires,
            ],
        )

    def issue(self, *, vetted, model_id, engine_model, prompt, lifetime=180):
        """Used by a trusted, already-authorized issuer, never by HTTP input."""
        if not self._enabled or type(lifetime) is not int or not 0 < lifetime <= 300:
            raise WorkspaceUsageNotAdmitted("isolated workspace issuer unavailable")
        attempt = PilotAttempt(uuid4(), uuid4(), vetted, engine_model)
        intent = self._intent(attempt, model_id, prompt)
        return self._grant_for_intent(intent, int(self._clock()) + lifetime)

    def _grant_for_intent(self, intent, expiry):
        now = int(self._clock())
        if (
            not self._enabled
            or type(expiry) is not int
            or not now < expiry <= now + 300
        ):
            raise WorkspaceUsageNotAdmitted("isolated workspace grant expired")
        return IssuedWorkspaceOperation(
            intent.operation_key, expiry, self._sign_grant(intent, expiry)
        )

    async def _db(self, fn, *args):
        # A driver call may finish after cancellation or a lost commit ack.
        # Never infer success from that uncertainty. Hold capacity until the
        # thread actually returns; a timed-out transaction is not retried.
        if self._slots.locked():
            raise WorkspaceUsageNotAdmitted("isolated workspace journal busy")
        await self._slots.acquire()
        task = asyncio.create_task(asyncio.to_thread(fn, *args))

        def release(completed):
            self._slots.release()
            if not completed.cancelled():
                completed.exception()

        task.add_done_callback(release)
        async with asyncio.timeout(self._budget):
            return await asyncio.shield(task)

    def _verify_grant(self, grant, attempt, model_id, prompt):
        if not self._enabled or type(grant) is not IssuedWorkspaceOperation:
            raise WorkspaceUsageNotAdmitted("isolated workspace use disabled")
        now = int(self._clock())
        if (
            grant.key != attempt.operation_key
            or type(grant.expires) is not int
            or not now < grant.expires <= now + 300
            or type(grant.signature) is not bytes
            or len(grant.signature) != 32
        ):
            raise WorkspaceUsageNotAdmitted("invalid isolated workspace grant")
        intent = self._intent(attempt, model_id, prompt)
        if not hmac.compare_digest(
            grant.signature, self._sign_grant(intent, grant.expires)
        ):
            raise WorkspaceUsageNotAdmitted("invalid isolated workspace grant")
        return intent

    async def prepare_response(
        self,
        *,
        grant: IssuedWorkspaceOperation,
        attempt: PilotAttempt,
        model_id: str,
        prompt: str,
        currently_authorized,
        stream_transport,
        timeout_seconds: Optional[float] = None,
    ):
        """Reserve once, then prepare the existing bounded ASGI projection.

        The caller must supply its real fresh, exact-attempt authorization and
        vetted transport. A hard DB/transport deadline on the connection factory
        is required; this asyncio adapter cannot cancel SQL in a running thread.
        """
        intent = self._verify_grant(grant, attempt, model_id, prompt)
        if await currently_authorized(attempt) is not True:
            raise WorkspaceUsageNotAdmitted("workspace use denied")
        if grant.expires <= int(self._clock()):
            raise WorkspaceUsageNotAdmitted("isolated workspace grant expired")
        v = attempt.target
        bound = UsageAttempt(
            intent,
            attempt.attempt_id,
            (
                v.active_target.model_id,
                v.model_instance_id,
                v.worker_id,
                v.worker_principal_id,
                v.cluster_id,
            ),
        )
        reservation = await self._db(self._journal.reserve, bound)
        if (
            type(reservation) is not Reservation
            or reservation.created is not True
            or reservation.attempt != bound
        ):
            raise WorkspaceUsageNotAdmitted("isolated workspace attempt unavailable")

        async def engine(receipt):
            if (
                type(receipt) is not StreamCompletionReceipt
                or receipt.operation_key != attempt.operation_key
                or receipt.attempt_id != attempt.attempt_id
                or receipt.target != attempt.target
                or receipt.engine_model != attempt.expected_engine_model
                or receipt.profile is not StreamProfile.OPENAI_CHAT_FINAL_USAGE_V1
                or receipt.source is not StreamSource.RAW_BOUND_DIRECT_WORKER
                or not re.fullmatch(r"[0-9a-f]{64}", receipt.response_sha256)
            ):
                raise WorkspaceUsageNotAdmitted("invalid isolated worker evidence")
            usage = receipt.usage
            mac = _sealed(
                self._evidence_key,
                b"gpustack-workspace-engine-evidence-v1",
                [
                    *intent.key,
                    intent.route,
                    intent.route_owner,
                    intent.request_mac.hex(),
                    str(bound.attempt_id),
                    *bound.placement,
                    receipt.profile.value,
                    receipt.source.value,
                    receipt.engine_model,
                    receipt.upstream_completion_id,
                    receipt.response_sha256,
                    receipt.final_reason,
                    usage.input_tokens,
                    usage.output_tokens,
                    usage.total_tokens,
                    usage.cached_input_tokens,
                ],
            )
            evidence = EngineEvidence(
                mac,
                usage.input_tokens,
                usage.output_tokens,
                usage.total_tokens,
                usage.cached_input_tokens,
                receipt.final_reason,
            )
            await self._db(self._journal.record_engine, bound, evidence)

        async def delivered(status):
            outcome = {
                WorkspaceStreamStatus.FINISHED: StreamOutcome.ASGI_SENT,
                WorkspaceStreamStatus.WITHHELD: StreamOutcome.WITHHELD,
                WorkspaceStreamStatus.INCOMPLETE: StreamOutcome.INCOMPLETE,
            }[status]
            await self._db(self._journal.record_outcome, bound, outcome)

        async def produce(emit):
            timing = (
                {} if timeout_seconds is None else {"timeout_seconds": timeout_seconds}
            )
            return await project_workspace_worker_stream(
                attempt,
                currently_authorized=currently_authorized,
                open_bound=lambda candidate: stream_transport(candidate, prompt),
                send_visible=emit,
                observe_verified_engine=engine,
                enabled=True,
                profile=StreamProfile.OPENAI_CHAT_FINAL_USAGE_V1,
                **timing,
            )

        return WorkspaceBrowserStreamResponse(
            organization_id=intent.consumer,
            model_id=model_id,
            produce=produce,
            on_delivery=delivered,
        )
