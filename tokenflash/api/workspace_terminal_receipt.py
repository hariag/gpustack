"""Offline, default-closed, non-billing terminal validation for the lab pilot.

No worker client, persistence, retry, ledger, middleware or router is attached.
The observation must be constructed at a trusted internal transport boundary;
no client header, URL, or upstream body may supply its attempt identity.
"""

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple
from uuid import UUID

from tokenflash.api.workspace_worker_binding import VettedPilotTarget
from tokenflash.schemas.model_usage import OperationEnum

_MAX_RESPONSE_BYTES = 128 * 1024
_MAX_TEXT_CHARS = 32 * 1024
_MAX_TOKENS = 1_000_000


@dataclass(frozen=True)
class PilotAttempt:
    """Stable, server-bound operation key and distinct per-dispatch attempt ID."""

    operation_key: UUID
    attempt_id: UUID
    target: VettedPilotTarget
    expected_engine_model: str


@dataclass(frozen=True)
class ObservedWorkerReply:
    """In-band body plus out-of-band metadata recorded by trusted transport."""

    attempt_id: UUID
    target: VettedPilotTarget
    complete_transport: bool
    status: int
    content_type: str
    body: bytes


@dataclass(frozen=True)
class WorkerTokenUsage:
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cached_input_tokens: Optional[int]


class ReceiptProvenance(str, Enum):
    DIRECT_WORKER_TERMINAL_JSON = "direct_worker_terminal_json"


@dataclass(frozen=True)
class PilotCompletionReceipt:
    operation_key: UUID
    attempt_id: UUID
    target: VettedPilotTarget
    upstream_completion_id: str
    engine_model: str
    final_reason: str
    usage: WorkerTokenUsage
    response_sha256: str
    provenance: ReceiptProvenance = ReceiptProvenance.DIRECT_WORKER_TERMINAL_JSON
    # This is evidence of an observed worker completion, not a client delivery
    # ack, a billing row, or a durable exactly-once claim.


class PilotTerminalStatus(str, Enum):
    DISABLED = "disabled"
    UNCORRELATED = "uncorrelated"
    TRANSPORT_INCOMPLETE = "transport_incomplete"
    UPSTREAM_FAILURE = "upstream_failure"
    INVALID_TERMINAL = "invalid_terminal"
    WORKER_COMPLETED = "worker_completed"


@dataclass(frozen=True)
class PilotTerminal:
    status: PilotTerminalStatus
    receipt: Optional[PilotCompletionReceipt] = None
    text: Optional[str] = None


class _InvalidTerminal(ValueError):
    pass


def _unique_pairs(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise _InvalidTerminal("duplicate JSON member")
        result[key] = value
    return result


def _reject_constant(_value: str):
    raise _InvalidTerminal("non-finite JSON constant")


def _bounded_label(value: object, limit: int = 255) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value.strip() == value
        and all(ch.isprintable() for ch in value)
    )


def _token_count(value: object) -> int:
    if type(value) is not int or not 0 <= value <= _MAX_TOKENS:
        raise _InvalidTerminal("missing or invalid token count")
    return value


def _read_usage(value: object) -> WorkerTokenUsage:
    if not isinstance(value, dict):
        raise _InvalidTerminal("missing authentic worker usage")
    input_tokens = _token_count(value.get("prompt_tokens"))
    output_tokens = _token_count(value.get("completion_tokens"))
    total = _token_count(value.get("total_tokens"))
    # A completed, non-empty answer to this pilot's non-empty chat request
    # cannot prove real engine usage with a zero-filled input/output pair.
    if not input_tokens or not output_tokens or total != input_tokens + output_tokens:
        raise _InvalidTerminal("inconsistent token totals")
    cached = None
    details = value.get("prompt_tokens_details")
    if details is not None:
        if not isinstance(details, dict):
            raise _InvalidTerminal("invalid prompt token details")
        if "cached_tokens" in details:
            cached = _token_count(details["cached_tokens"])
            if cached > input_tokens:
                raise _InvalidTerminal("cached input exceeds total input")
    return WorkerTokenUsage(input_tokens, output_tokens, total, cached)


def _read_text_completion(
    value: object, expected_model: str
) -> Tuple[str, str, str, WorkerTokenUsage]:
    if (
        not isinstance(value, dict)
        or value.get("object") != "chat.completion"
        or value.get("model") != expected_model
        or not _bounded_label(value.get("id"))
        or "error" in value
    ):
        raise _InvalidTerminal("not the expected text completion")
    choices = value.get("choices")
    if not isinstance(choices, list) or len(choices) != 1:
        raise _InvalidTerminal("expected one completed choice")
    choice = choices[0]
    if (
        not isinstance(choice, dict)
        or type(choice.get("index")) is not int
        or choice["index"] != 0
        or "delta" in choice
        or "text" in choice
    ):
        raise _InvalidTerminal("invalid completion index")
    reason = choice.get("finish_reason")
    if reason not in ("stop", "length"):
        raise _InvalidTerminal("no supported final reason")
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise _InvalidTerminal("not an assistant text message")
    if any(
        message.get(field) is not None
        for field in ("tool_calls", "function_call", "audio", "refusal")
    ):
        raise _InvalidTerminal("unexpected non-text response")
    text = message.get("content")
    if not isinstance(text, str) or not text.strip() or len(text) > _MAX_TEXT_CHARS:
        raise _InvalidTerminal("empty or unbounded text")
    # Reject unpaired escapes that parse as Python strings but cannot be
    # delivered as UTF-8.
    text.encode("utf-8", errors="strict")
    usage = _read_usage(value.get("usage"))
    return value["id"], reason, text, usage


def _matches_attempt(attempt: PilotAttempt, reply: ObservedWorkerReply) -> bool:
    return (
        isinstance(attempt.attempt_id, UUID)
        and isinstance(attempt.operation_key, UUID)
        and attempt.attempt_id.int != 0
        and attempt.operation_key.int != 0
        and attempt.attempt_id != attempt.operation_key
        and reply.attempt_id == attempt.attempt_id
        and reply.target == attempt.target
        and attempt.target.active_target.decision.operation
        is OperationEnum.CHAT_COMPLETION
        and _bounded_label(attempt.expected_engine_model)
    )


def validate_workspace_terminal(
    attempt: PilotAttempt,
    reply: ObservedWorkerReply,
    *,
    enabled: bool = False,
) -> PilotTerminal:
    """Return observations only; repetition is not an idempotent write.

    This validates an already bounded buffer. A future HTTP client must stop
    reading at the byte limit rather than buffering an unbounded payload.
    """
    if enabled is not True:
        return PilotTerminal(PilotTerminalStatus.DISABLED)
    if not _matches_attempt(attempt, reply):
        return PilotTerminal(PilotTerminalStatus.UNCORRELATED)
    if reply.complete_transport is not True:
        return PilotTerminal(PilotTerminalStatus.TRANSPORT_INCOMPLETE)
    if type(reply.status) is not int or reply.status != 200:
        return PilotTerminal(PilotTerminalStatus.UPSTREAM_FAILURE)
    if (
        not isinstance(reply.content_type, str)
        or reply.content_type.partition(";")[0].strip().lower() != "application/json"
        or type(reply.body) is not bytes
        or not 0 < len(reply.body) <= _MAX_RESPONSE_BYTES
    ):
        return PilotTerminal(PilotTerminalStatus.INVALID_TERMINAL)
    try:
        payload = json.loads(
            reply.body.decode("utf-8"),
            object_pairs_hook=_unique_pairs,
            parse_constant=_reject_constant,
        )
        upstream_id, reason, text, usage = _read_text_completion(
            payload, attempt.expected_engine_model
        )
    except (ValueError, RecursionError):
        return PilotTerminal(PilotTerminalStatus.INVALID_TERMINAL)

    return PilotTerminal(
        PilotTerminalStatus.WORKER_COMPLETED,
        receipt=PilotCompletionReceipt(
            operation_key=attempt.operation_key,
            attempt_id=attempt.attempt_id,
            target=attempt.target,
            upstream_completion_id=upstream_id,
            engine_model=attempt.expected_engine_model,
            final_reason=reason,
            usage=usage,
            response_sha256=hashlib.sha256(reply.body).hexdigest(),
        ),
        text=text,
    )
