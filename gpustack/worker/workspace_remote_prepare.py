"""Private Worker protocol for exact CPU chat preparation; not registered by default."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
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


class RemotePrepareUnavailable(RuntimeError):
    pass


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
        self, client: aiohttp.ClientSession, path: str, body: dict
    ) -> dict:
        async with client.post(
            self._origin + path,
            json=body,
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=10),
            headers={"Accept-Encoding": "identity"},
        ) as reply:
            if reply.status != 200 or reply.content_type != "application/json":
                raise RemotePrepareUnavailable
            data = bytearray()
            async for chunk in reply.content.iter_chunked(8192):
                data.extend(chunk)
                if len(data) > 128 * 1024:
                    raise RemotePrepareUnavailable
            value = json.loads(data)
            if not isinstance(value, dict):
                raise RemotePrepareUnavailable
            return value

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
            raise RemotePrepareUnavailable
        launch = await self._gate.observe_candidate_launch(
            endpoint, expected=target, attempt_id=frame.attempt
        )
        if launch is None:
            raise RemotePrepareUnavailable
        template = {
            "messages": [message.model_dump() for message in frame.messages],
            "chat_template_kwargs": {"enable_thinking": False},
        }
        prompt = (await self._engine(client, "/apply-template", template)).get("prompt")
        if not isinstance(prompt, str) or not 0 < len(prompt) <= 32768:
            raise RemotePrepareUnavailable
        ids = (
            await self._engine(
                client,
                "/tokenize",
                {"content": prompt, "add_special": True, "parse_special": True},
            )
        ).get("tokens")
        if not isinstance(ids, list) or not 0 < len(ids) + frame.max_tokens <= 1024:
            raise RemotePrepareUnavailable
        if not ids or any(type(token) is not int or token < 0 for token in ids):
            raise RemotePrepareUnavailable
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
        if launch != await self._gate.observe_candidate_launch(
            endpoint, expected=target, attempt_id=frame.attempt
        ):
            raise RemotePrepareUnavailable
        digest = sha256(payload.encode()).digest()
        claim = PreparedWorkerCall(
            target,
            frame.attempt,
            frame.operation,
            launch,
            datetime.now(timezone.utc) + timedelta(seconds=25),
            digest,
        )
        if not self._gate.remember(claim):
            raise RemotePrepareUnavailable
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
