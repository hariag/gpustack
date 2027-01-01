"""Default-closed, private adapter behind an authenticated dedicated route.

The unresolved call site must supply fresh catalog rows and a server-issued
attestation for the exact worker JSON. A DTO or a gateway access log does not
authenticate an actor, a worker or a terminal response on its own.
"""

from hashlib import sha256

import aiohttp

from tokenflash.api.workspace_terminal_receipt import (
    ObservedWorkerReply,
    PilotAttempt,
    _MAX_RESPONSE_BYTES,
)
from tokenflash.gateway.utils import model_instance_prefix, router_header_key
from tokenflash.schemas.models import ModelInstance
from tokenflash.schemas.workers import Worker
from tokenflash.server.worker_request import read_worker_terminal_json
from tokenflash.server.workspace_quota_admission import EnforcedChatTokenBound
from tokenflash.server.workspace_quota_dispatch import open_bound_dispatch
from tokenflash.server.workspace_quota_settlement import (
    TerminalJournalOutcome,
    journal_workspace_chat_terminal,
)


async def dispatch_workspace_native_terminal(
    *,
    attempt,
    bound,
    admission,
    worker,
    instance,
    prepared_body,
    open_session,
    currently_authorized,
    enabled=False,
):
    """Open exactly once, perform the native worker request and journal receipt.

    Return a journal outcome, not a client response. Cancellation propagates;
    a lost or incomplete terminal does not reduce the reservation. The scope
    intentionally excludes API keys and tunnel/SSE/fallback semantics.
    """
    if (
        enabled is not True
        or type(attempt) is not PilotAttempt
        or type(bound) is not EnforcedChatTokenBound
        or bound.attempt is not attempt
        or type(worker) is not Worker
        or type(instance) is not ModelInstance
        or type(prepared_body) is not bytes
        or bound.worker_payload_digest != sha256(prepared_body).digest()
    ):
        return TerminalJournalOutcome.CONFLICT
    target = attempt.target
    if (
        target.active_target.decision.api_key_id is not None
        or worker.id != target.worker_id
        or worker.cluster_id != target.cluster_id
        or worker.system_principal_id != target.worker_principal_id
        or worker.deleted_at is not None
        or worker.get_proxy_address() is not None
        or instance.id != target.model_instance_id
        or instance.worker_id != target.worker_id
        or instance.cluster_id != target.cluster_id
        or instance.model_id != target.active_target.model_id
        or instance.deleted_at is not None
    ):
        return TerminalJournalOutcome.CONFLICT

    op = dict(
        attempt=attempt,
        bound=bound,
        admission=admission,
        open_session=open_session,
        enabled=True,
    )
    if not await open_bound_dispatch(**op, currently_authorized=currently_authorized):
        return TerminalJournalOutcome.NO_OPEN_BINDING
    try:
        # A private direct session avoids ambient HTTP proxies, shared cookies,
        # middleware, implicit caller-supplied headers and client retry policy.
        async with aiohttp.ClientSession(trust_env=False) as direct_client:
            content_type, body = await read_worker_terminal_json(
                worker=worker,
                data=prepared_body,
                headers={
                    router_header_key: f"{model_instance_prefix(instance)}.static",
                    "Content-Type": "application/json",
                    "Accept-Encoding": "identity",
                },
                timeout=aiohttp.ClientTimeout(total=45, sock_connect=5, sock_read=30),
                no_proxy_client=direct_client,
                max_response_bytes=_MAX_RESPONSE_BYTES,
            )
    except (aiohttp.ClientError, TimeoutError):
        return TerminalJournalOutcome.CONFLICT
    return await journal_workspace_chat_terminal(
        **op,
        reply=ObservedWorkerReply(
            attempt.attempt_id,
            target,
            True,
            200,
            content_type,
            body,
        ),
    )
