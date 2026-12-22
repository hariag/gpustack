"""One-shot workspace chat preparation on a trusted local llama.cpp engine.

No route or credentials are implemented here. The future Worker adapter must
already own the pinned engine process and private socket and receive a
verified, server-issued operation. Local affinity is not remote peer proof.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from uuid import UUID

import aiohttp

_BUDGET = 128 * 1024
_MAX_MESSAGES = 24
_MAX_MESSAGE_BYTES = 24 * 1024


class WorkspacePreparationUnavailable(ValueError):
    """A trustworthy exact preparation cannot be issued."""


@dataclass(frozen=True)
class PreparedWorkspaceChat:
    operation_id: UUID
    worker_generation: UUID
    payload_digest: bytes
    prompt_digest: bytes
    input_tokens: int
    max_output_tokens: int


class DedicatedLlamaWorkspaceCall:
    """A single already-authorized attempt on an operator-owned local engine.

    The private socket directory must be inaccessible to other users. Socket
    identity is checked before and after I/O, not as a replacement for the
    Worker's normal process supervision or peer authentication. The single-use
    object is not a durable cross-process replay ledger.
    """

    def __init__(
        self,
        *,
        engine_socket: Path,
        model_alias: str,
        generation: UUID,
        operation_id: UUID,
        context_limit: int,
        enabled: bool = False,
    ):
        self._path = engine_socket
        self._model = model_alias
        self._generation = generation
        self._operation = operation_id
        self._limit = context_limit
        self._enabled = enabled
        self._lock = asyncio.Lock()
        self._intent: tuple[PreparedWorkspaceChat, bytes] | None = None
        self._used = False
        self._session: aiohttp.ClientSession | None = None
        self._fingerprint: tuple[int, int, int] | None = None

    def _socket_affinity(self) -> tuple[int, int, int]:
        parent = self._path.parent.lstat()
        sock = self._path.lstat()
        if (
            not stat.S_ISDIR(parent.st_mode)
            or parent.st_uid != os.geteuid()
            or parent.st_mode & 0o077
            or not stat.S_ISSOCK(sock.st_mode)
            or sock.st_uid != os.geteuid()
        ):
            raise WorkspacePreparationUnavailable("engine socket is not private")
        return sock.st_dev, sock.st_ino, sock.st_ctime_ns

    async def __aenter__(self):
        if (
            self._enabled is not True
            or self._used
            or self._session is not None
            or type(self._operation) is not UUID
            or type(self._generation) is not UUID
            or not self._operation.int
            or not self._generation.int
            or type(self._limit) is not int
            or not 1 <= self._limit <= 32768
            or not self._path.is_absolute()
            or not isinstance(self._model, str)
            or not 1 <= len(self._model) <= 80
            or not self._model.isascii()
            or not self._model.isprintable()
        ):
            raise WorkspacePreparationUnavailable("engine is not enrolled")
        self._fingerprint = self._socket_affinity()
        self._session = aiohttp.ClientSession(
            connector=aiohttp.UnixConnector(path=str(self._path)),
            trust_env=False,
            timeout=aiohttp.ClientTimeout(total=40, sock_connect=3, sock_read=30),
            auto_decompress=False,
        )
        return self

    async def __aexit__(self, *_exc):
        self._used = True
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def _post_json(self, path: str, data: bytes) -> tuple[str, bytes, dict]:
        if self._session is None or self._socket_affinity() != self._fingerprint:
            raise WorkspacePreparationUnavailable("engine changed")
        async with self._session.post(
            "http://local-engine" + path,
            data=data,
            allow_redirects=False,
            headers={"Content-Type": "application/json", "Accept-Encoding": "identity"},
        ) as response:
            if (
                response.status != 200
                or response.content_type != "application/json"
                or response.headers.get("Content-Encoding", "identity").lower()
                != "identity"
                or (
                    response.content_length is not None
                    and not 0 < response.content_length <= _BUDGET
                )
            ):
                raise WorkspacePreparationUnavailable("unsupported engine response")
            raw = bytearray()
            async for chunk in response.content.iter_chunked(8192):
                if len(raw) + len(chunk) > _BUDGET:
                    raise WorkspacePreparationUnavailable(
                        "engine response exceeds limit"
                    )
                raw.extend(chunk)
        if self._socket_affinity() != self._fingerprint:
            raise WorkspacePreparationUnavailable("engine changed")
        try:
            decoded = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError) as exc:
            raise WorkspacePreparationUnavailable("invalid engine JSON") from exc
        if type(decoded) is not dict:
            raise WorkspacePreparationUnavailable("invalid engine response")
        return response.headers["Content-Type"], bytes(raw), decoded

    @staticmethod
    def _encode(value: dict) -> bytes:
        return json.dumps(
            value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")

    async def prepare(
        self,
        *,
        messages: tuple[tuple[str, str], ...],
        max_output_tokens: int,
    ) -> PreparedWorkspaceChat:
        """Render/tokenize the exact allowlisted text chat on this local engine."""
        async with self._lock:
            if (
                self._used
                or self._intent is not None
                or type(messages) is not tuple
                or not 1 <= len(messages) <= _MAX_MESSAGES
                or type(max_output_tokens) is not int
                or not 1 <= max_output_tokens <= min(self._limit, 256)
            ):
                raise WorkspacePreparationUnavailable("unsupported chat bound")
            normalized = []
            size = 0
            for message in messages:
                if type(message) is not tuple or len(message) != 2:
                    raise WorkspacePreparationUnavailable("unsupported message")
                role, content = message
                if (
                    role not in ("user", "assistant", "system")
                    or type(content) is not str
                    or not content.strip()
                ):
                    raise WorkspacePreparationUnavailable("unsupported message")
                size += len(content.encode("utf-8"))
                if size > _MAX_MESSAGE_BYTES:
                    raise WorkspacePreparationUnavailable("chat exceeds text budget")
                normalized.append(dict(role=role, content=content))
            if normalized[-1]["role"] != "user":
                raise WorkspacePreparationUnavailable("chat must end in a user message")
            template = dict(
                messages=normalized,
                chat_template_kwargs={"enable_thinking": False},
            )
            _, _, rendered = await self._post_json(
                "/apply-template", self._encode(template)
            )
            prompt = rendered.get("prompt")
            if (
                type(prompt) is not str
                or not prompt
                or len(prompt.encode("utf-8")) > _BUDGET
            ):
                raise WorkspacePreparationUnavailable("invalid rendered prompt")
            _, _, tokenized = await self._post_json(
                "/tokenize",
                self._encode(
                    dict(content=prompt, add_special=True, parse_special=True)
                ),
            )
            tokens = tokenized.get("tokens")
            if (
                type(tokens) is not list
                or not tokens
                or any(type(token) is not int or token < 0 for token in tokens)
                or len(tokens) + max_output_tokens > self._limit
            ):
                raise WorkspacePreparationUnavailable("token bound exceeds context")
            payload = self._encode(
                dict(
                    model=self._model,
                    **template,
                    max_tokens=max_output_tokens,
                    temperature=0,
                    stream=False,
                )
            )
            prepared = PreparedWorkspaceChat(
                self._operation,
                self._generation,
                sha256(payload).digest(),
                sha256(prompt.encode("utf-8")).digest(),
                len(tokens),
                max_output_tokens,
            )
            self._intent = (prepared, payload)
            return prepared

    async def invoke(
        self,
        *,
        admission: PreparedWorkspaceChat,
    ) -> tuple[str, bytes]:
        """Send this exact one-shot payload; record proof only after full reply.

        Caller must durably admit the same prepared tuple before invoking in the
        product. Mere possession of this DTO is not durable quota admission.
        """
        async with self._lock:
            if (
                self._used
                or self._intent is None
                or type(admission) is not PreparedWorkspaceChat
                or self._intent[0] != admission
            ):
                raise WorkspacePreparationUnavailable("prepared operation unavailable")
            self._used = True
            prepared, payload = self._intent
            self._intent = None
            media, raw, reply = await self._post_json("/v1/chat/completions", payload)
            usage = reply.get("usage")
            if (
                reply.get("object") != "chat.completion"
                or reply.get("model") != self._model
                or type(usage) is not dict
                or type(usage.get("prompt_tokens")) is not int
                or type(usage.get("completion_tokens")) is not int
                or type(usage.get("total_tokens")) is not int
                or usage["prompt_tokens"] != prepared.input_tokens
                or not 0 < usage["completion_tokens"] <= prepared.max_output_tokens
                or usage["total_tokens"]
                != usage["prompt_tokens"] + usage["completion_tokens"]
            ):
                raise WorkspacePreparationUnavailable("usage contradicts preparation")
            return media, raw
