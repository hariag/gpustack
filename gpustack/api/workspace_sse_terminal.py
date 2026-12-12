"""Unregistered direct-worker SSE terminal observer, default closed.

One conservative OpenAI Chat Completions profile: n=1, include_usage=true,
no continuous usage, raw direct-worker stream. Validation does no I/O or writes.
"""

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from typing import Iterator, Optional, Tuple
from uuid import UUID

from gpustack.api.workspace_terminal_receipt import (
    ObservedWorkerReply,
    PilotAttempt,
    PilotTerminalStatus,
    WorkerTokenUsage,
    _InvalidTerminal,
    _bounded_label,
    _matches_attempt,
    _read_usage,
    _reject_constant,
    _unique_pairs,
)
from gpustack.api.workspace_worker_binding import VettedPilotTarget

_MAX_BYTES = 256 * 1024
_MAX_SEGMENTS = 4096
_MAX_EVENTS = 2048
_MAX_EVENT_BYTES = 16 * 1024
_MAX_TEXT_CHARS = 32 * 1024


class StreamProfile(str, Enum):
    OPENAI_CHAT_FINAL_USAGE_V1 = "openai_chat_final_usage_v1"


class StreamSource(str, Enum):
    RAW_BOUND_DIRECT_WORKER = "raw_bound_direct_worker"


@dataclass(frozen=True)
class ObservedWorkerStream:
    """Only the verified internal transport may construct this envelope.

    Metadata is out of band, never supplied by SSE itself. A future reader
    must enforce byte/chunk bounds while reading and observe normal HTTP EOF;
    complete_transport must be false on timeout, truncation or cancellation.
    """

    attempt_id: UUID
    target: VettedPilotTarget
    source: StreamSource
    complete_transport: bool
    status: int
    content_type: str
    chunks: Tuple[bytes, ...]


@dataclass(frozen=True)
class StreamCompletionReceipt:
    operation_key: UUID
    attempt_id: UUID
    target: VettedPilotTarget
    upstream_completion_id: str
    engine_model: str
    final_reason: str
    usage: WorkerTokenUsage
    response_sha256: str
    profile: StreamProfile
    source: StreamSource
    # This contains no SSE content, client-delivery ack, or persistence/billing claim.


@dataclass(frozen=True)
class StreamCompletion:
    status: PilotTerminalStatus
    receipt: Optional[StreamCompletionReceipt] = None


def _bounded_raw(chunks: Tuple[bytes, ...]) -> bytes:
    if type(chunks) is not tuple or not 0 < len(chunks) <= _MAX_SEGMENTS:
        raise _InvalidTerminal("invalid segment count")
    size = 0
    for chunk in chunks:
        if type(chunk) is not bytes or not chunk:
            raise _InvalidTerminal("invalid byte segment")
        size += len(chunk)
        if size > _MAX_BYTES:
            raise _InvalidTerminal("response exceeds bounded profile")
    return b"".join(chunks)


def _events(raw: bytes) -> Iterator[bytes]:
    # This profile accepts LF and CRLF, including CRLF across read segments,
    # but not bare CR, BOM, named events, multiple data lines, or partial frames.
    wire = raw.replace(b"\r\n", b"\n")
    if b"\r" in wire or not wire.endswith(b"\n\n"):
        raise _InvalidTerminal("partial or invalid event delimiter")
    frames = wire.split(b"\n\n")
    if len(frames) > _MAX_EVENTS + 1:
        raise _InvalidTerminal("too many events")
    for frame in frames[:-1]:
        if not frame:
            continue
        if len(frame) > _MAX_EVENT_BYTES:
            raise _InvalidTerminal("event too large")
        frame.decode("utf-8", errors="strict")
        lines = frame.split(b"\n")
        # Keep-alive comments are allowed before DONE; yield an empty marker
        # so that even a valid comment is rejected after the terminal marker.
        if all(line.startswith(b":") for line in lines):
            yield b""
        elif len(lines) == 1 and lines[0].startswith(b"data:"):
            value = lines[0][5:]
            value = value[1:] if value.startswith(b" ") else value
            if not value:
                raise _InvalidTerminal("empty data event")
            yield value
        else:
            raise _InvalidTerminal("unsupported SSE frame")


def _parse_chunk(data: bytes, model: str) -> dict:
    obj = json.loads(
        data.decode("utf-8"),
        object_pairs_hook=_unique_pairs,
        parse_constant=_reject_constant,
    )
    if (
        not isinstance(obj, dict)
        or "error" in obj
        or obj.get("object") != "chat.completion.chunk"
        or obj.get("model") != model
        or not _bounded_label(obj.get("id"))
        or not isinstance(obj.get("choices"), list)
    ):
        raise _InvalidTerminal("wrong completion envelope")
    return obj


def _single_choice(choices: list) -> Tuple[dict, Optional[str]]:
    if len(choices) != 1 or not isinstance(choices[0], dict):
        raise _InvalidTerminal("not a single text choice")
    choice = choices[0]
    if type(choice.get("index")) is not int or choice["index"] != 0:
        raise _InvalidTerminal("wrong choice index")
    reason = choice.get("finish_reason")
    delta = choice.get("delta")
    if reason not in (None, "stop", "length") or not isinstance(delta, dict):
        raise _InvalidTerminal("unsupported terminal reason or delta")
    # Null provider schema placeholders for non-text fields are harmless,
    # but populated tools/reasoning/audio and snapshot messages are not this profile.
    if (
        "message" in choice
        or "text" in choice
        or any(
            value is not None
            for key, value in delta.items()
            if key not in ("role", "content")
        )
    ):
        raise _InvalidTerminal("non-text or unsupported delta")
    return delta, reason


@dataclass
class _Progress:
    upstream_id: Optional[str] = None
    finish_reason: Optional[str] = None
    usage: Optional[WorkerTokenUsage] = None
    assistant_seen: bool = False
    nonblank_text: bool = False
    text_chars: int = 0
    done: bool = False

    def accept(self, data: bytes, model: str) -> Optional[str]:
        if self.done:
            raise _InvalidTerminal("post-terminal event")
        if data == b"":
            return None
        if data == b"[DONE]":
            if self.usage is None or self.finish_reason is None:
                raise _InvalidTerminal("DONE is not token or completion proof")
            self.done = True
            return None
        obj = _parse_chunk(data, model)
        if self.upstream_id is None:
            self.upstream_id = obj["id"]
        elif self.upstream_id != obj["id"]:
            raise _InvalidTerminal("changed upstream completion ID")
        choices = obj["choices"]
        if choices == []:
            if self.finish_reason is None or self.usage is not None:
                raise _InvalidTerminal("unexpected/duplicate usage terminal")
            self.usage = _read_usage(obj.get("usage"))
            return None
        if self.finish_reason is not None or obj.get("usage") is not None:
            raise _InvalidTerminal("duplicate finish or non-final usage")
        delta, reason = _single_choice(choices)
        role = delta.get("role")
        if role is not None:
            if role != "assistant" or self.assistant_seen:
                raise _InvalidTerminal("wrong or repeated role")
            self.assistant_seen = True
        text = delta.get("content")
        if text is not None:
            if not isinstance(text, str) or not self.assistant_seen:
                raise _InvalidTerminal("invalid assistant content")
            text.encode("utf-8", errors="strict")
            self.text_chars += len(text)
            if self.text_chars > _MAX_TEXT_CHARS:
                raise _InvalidTerminal("text exceeds profile bound")
            self.nonblank_text = self.nonblank_text or bool(text.strip())
        if reason is not None:
            if not self.assistant_seen or not self.nonblank_text:
                raise _InvalidTerminal("no nonempty assistant answer")
            self.finish_reason = reason
        return text


def validate_workspace_stream_terminal(
    attempt: PilotAttempt,
    reply: ObservedWorkerStream,
    *,
    enabled: bool = False,
    profile: Optional[StreamProfile] = None,
) -> StreamCompletion:
    """Return evidence of complete worker output only, never client delivery."""
    if enabled is not True or profile is not StreamProfile.OPENAI_CHAT_FINAL_USAGE_V1:
        return StreamCompletion(PilotTerminalStatus.DISABLED)
    meta = ObservedWorkerReply(
        reply.attempt_id,
        reply.target,
        reply.complete_transport,
        reply.status,
        reply.content_type,
        b"",
    )
    if reply.source is not StreamSource.RAW_BOUND_DIRECT_WORKER or not _matches_attempt(
        attempt, meta
    ):
        return StreamCompletion(PilotTerminalStatus.UNCORRELATED)
    if reply.complete_transport is not True:
        return StreamCompletion(PilotTerminalStatus.TRANSPORT_INCOMPLETE)
    if type(reply.status) is not int or reply.status != 200:
        return StreamCompletion(PilotTerminalStatus.UPSTREAM_FAILURE)
    if (
        not isinstance(reply.content_type, str)
        or reply.content_type.partition(";")[0].strip().lower() != "text/event-stream"
    ):
        return StreamCompletion(PilotTerminalStatus.INVALID_TERMINAL)
    try:
        raw = _bounded_raw(reply.chunks)
        progress = _Progress()
        for data in _events(raw):
            progress.accept(data, attempt.expected_engine_model)
    except (ValueError, RecursionError):
        return StreamCompletion(PilotTerminalStatus.INVALID_TERMINAL)
    if not progress.done:
        return StreamCompletion(PilotTerminalStatus.TRANSPORT_INCOMPLETE)
    if (
        progress.upstream_id is None
        or progress.finish_reason is None
        or progress.usage is None
    ):
        return StreamCompletion(PilotTerminalStatus.INVALID_TERMINAL)
    return StreamCompletion(
        PilotTerminalStatus.WORKER_COMPLETED,
        StreamCompletionReceipt(
            attempt.operation_key,
            attempt.attempt_id,
            attempt.target,
            progress.upstream_id,
            attempt.expected_engine_model,
            progress.finish_reason,
            progress.usage,
            hashlib.sha256(raw).hexdigest(),
            profile,
            reply.source,
        ),
    )
