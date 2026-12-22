"""Private Worker protocol for exact CPU chat preparation; not registered by default."""

import json
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from typing import Literal
from uuid import UUID

import aiohttp
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from gpustack.utils.model_instance_workers import ModelInstanceEndpoint
from gpustack.worker.workspace_protected_proxy import (
    PreparedWorkerCall,
    WorkspaceProtectedProxy,
)
from gpustack.worker.workspace_proxy_fence import WorkspaceProxyTarget


class WorkspacePrepareMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "system", "assistant"]
    content: StrictStr = Field(min_length=1, max_length=4096)


class WorkspacePrepareFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: UUID
    attempt: UUID
    model_id: StrictInt = Field(ge=1)
    instance_id: StrictInt = Field(ge=1)
    worker_id: StrictInt = Field(ge=1)
    restart_count: StrictInt = Field(ge=0)
    messages: list[WorkspacePrepareMessage] = Field(min_length=1, max_length=16)
    max_tokens: StrictInt = Field(ge=1, le=128)


class PrepareStage(StrEnum):
    ENROLLMENT = "enrollment"
    LAUNCH_BEFORE = "launch_before"
    TEMPLATE = "template"
    TOKENIZE = "tokenize"
    CONTEXT = "context"
    PAYLOAD = "payload"
    LAUNCH_AFTER = "launch_after"
    CLAIM = "claim"
    INTERNAL = "internal"


class PrepareReason(StrEnum):
    POLICY = "policy"
    LAUNCH = "launch"
    IO = "io"
    HTTP = "http"
    MEDIA_TYPE = "media_type"
    RESPONSE_LIMIT = "response_limit"
    DECODE = "decode"
    SHAPE = "shape"
    CONTEXT_LIMIT = "context_limit"
    REJECTED = "rejected"


class RemotePrepareUnavailable(RuntimeError):
    def __init__(
        self,
        stage: PrepareStage,
        reason: PrepareReason,
        *,
        upstream_status: int | None = None,
    ):
        super().__init__("Worker preparation unavailable")
        self.stage = stage
        self.reason = reason
        self.upstream_status = (
            upstream_status
            if type(upstream_status) is int and 100 <= upstream_status <= 599
            else None
        )


class WorkerWorkspaceRemotePrepare:
    """A single CPU workload bound by trusted Worker policy, not by client input."""

    def __init__(
        self,
        gate: WorkspaceProtectedProxy,
        *,
        target: WorkspaceProxyTarget,
        model_alias: str,
        engine_origin: str,
        enabled: bool = False,
    ) -> None:
        self._gate = gate
        self._target = target
        self._model_alias = model_alias
        self._origin = engine_origin
        self._enabled = enabled

    async def _engine(
        self, client: aiohttp.ClientSession, stage: PrepareStage, body: dict
    ) -> dict:
        path = "/apply-template" if stage is PrepareStage.TEMPLATE else "/tokenize"
        try:
            async with client.post(
                self._origin + path,
                json=body,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=10),
                headers={"Accept-Encoding": "identity"},
            ) as reply:
                if reply.status != 200:
                    raise RemotePrepareUnavailable(
                        stage, PrepareReason.HTTP, upstream_status=reply.status
                    )
                if reply.content_type != "application/json":
                    raise RemotePrepareUnavailable(stage, PrepareReason.MEDIA_TYPE)
                data = bytearray()
                async for chunk in reply.content.iter_chunked(8192):
                    data.extend(chunk)
                    if len(data) > 128 * 1024:
                        raise RemotePrepareUnavailable(
                            stage, PrepareReason.RESPONSE_LIMIT
                        )
                try:
                    value = json.loads(data)
                except (ValueError, RecursionError):
                    raise RemotePrepareUnavailable(
                        stage, PrepareReason.DECODE
                    ) from None
                if not isinstance(value, dict):
                    raise RemotePrepareUnavailable(stage, PrepareReason.SHAPE)
                return value
        except (aiohttp.ClientError, OSError):
            raise RemotePrepareUnavailable(stage, PrepareReason.IO) from None

    async def _observe(
        self,
        endpoint: ModelInstanceEndpoint,
        target: WorkspaceProxyTarget,
        attempt_id: UUID,
        stage: PrepareStage,
    ):
        try:
            return await self._gate.observe_candidate_launch(
                endpoint, expected=target, attempt_id=attempt_id
            )
        except (OSError, ValueError):
            raise RemotePrepareUnavailable(stage, PrepareReason.IO) from None

    async def prepare(
        self,
        frame: WorkspacePrepareFrame,
        endpoint: ModelInstanceEndpoint,
        *,
        client: aiohttp.ClientSession,
    ) -> dict:
        target = WorkspaceProxyTarget(
            frame.model_id, frame.instance_id, frame.worker_id, frame.restart_count
        )
        if (
            self._enabled is not True
            or target != self._target
            or frame.operation.int == 0
            or frame.operation == frame.attempt
        ):
            raise RemotePrepareUnavailable(
                PrepareStage.ENROLLMENT, PrepareReason.POLICY
            )
        launch = await self._observe(
            endpoint, target, frame.attempt, PrepareStage.LAUNCH_BEFORE
        )
        if launch is None:
            raise RemotePrepareUnavailable(
                PrepareStage.LAUNCH_BEFORE, PrepareReason.LAUNCH
            )
        template = {
            "messages": [message.model_dump() for message in frame.messages],
            "chat_template_kwargs": {"enable_thinking": False},
        }
        prompt = (await self._engine(client, PrepareStage.TEMPLATE, template)).get(
            "prompt"
        )
        if not isinstance(prompt, str) or not 0 < len(prompt) <= 32768:
            raise RemotePrepareUnavailable(PrepareStage.TEMPLATE, PrepareReason.SHAPE)
        ids = (
            await self._engine(
                client,
                PrepareStage.TOKENIZE,
                {"content": prompt, "add_special": True, "parse_special": True},
            )
        ).get("tokens")
        if (
            not isinstance(ids, list)
            or not ids
            or any(type(token) is not int or token < 0 for token in ids)
        ):
            raise RemotePrepareUnavailable(PrepareStage.TOKENIZE, PrepareReason.SHAPE)
        if len(ids) + frame.max_tokens > 1024:
            raise RemotePrepareUnavailable(
                PrepareStage.CONTEXT, PrepareReason.CONTEXT_LIMIT
            )
        payload = json.dumps(
            {
                **template,
                "model": self._model_alias,
                "max_tokens": frame.max_tokens,
                "temperature": 0,
                "stream": False,
            },
            separators=(",", ":"),
            ensure_ascii=False,
        )
        if launch != await self._observe(
            endpoint, target, frame.attempt, PrepareStage.LAUNCH_AFTER
        ):
            raise RemotePrepareUnavailable(
                PrepareStage.LAUNCH_AFTER, PrepareReason.LAUNCH
            )
        try:
            digest = sha256(payload.encode()).digest()
        except UnicodeError:
            raise RemotePrepareUnavailable(
                PrepareStage.PAYLOAD, PrepareReason.DECODE
            ) from None
        claim = PreparedWorkerCall(
            target,
            frame.attempt,
            frame.operation,
            launch,
            datetime.now(UTC) + timedelta(seconds=25),
            digest,
        )
        if not self._gate.remember(claim):
            raise RemotePrepareUnavailable(PrepareStage.CLAIM, PrepareReason.REJECTED)
        return {
            "operation": str(frame.operation),
            "attempt": str(frame.attempt),
            "prompt": prompt,
            "input_tokens": len(ids),
            "max_tokens": frame.max_tokens,
            "payload": payload,
            "payload_digest": digest.hex(),
            "model": self._model_alias,
        }
