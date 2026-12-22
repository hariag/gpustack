"""Use the same authenticated Worker reverse connection for preparation and inference."""

from dataclasses import replace
from hashlib import sha256
import json
from uuid import uuid4

import h11

from gpustack.api.workspace_route_identity import NativeWorkspaceRouteIdentity
from gpustack.api.workspace_terminal_receipt import ObservedWorkerReply, PilotAttempt
from gpustack.api.workspace_worker_binding import VettedPilotTarget
from gpustack.schemas.workers import Worker
from gpustack.server.db import async_session
from gpustack.server.workspace_native_execution import PreparedNativeDispatch
from gpustack.server.workspace_quota_admission import EnforcedChatTokenBound
from gpustack.server.workspace_worker_tunnel import BoundWorkspaceTunnel
from gpustack.websocket_proxy.message_server import MessageServerHandler
from gpustack.worker.workspace_remote_prepare import WorkspacePrepareFrame

_LIMIT = 128 * 1024
_SUPPORTED = frozenset(("model", "messages", "stream", "max_tokens", "temperature"))


class WorkspaceRemoteNativeWorker:
    def __init__(self, handler: MessageServerHandler, *, enabled: bool = False):
        self._handler = handler
        self._enabled = enabled

    def protected_ingress_enabled(self) -> bool:
        return self._enabled is True and isinstance(self._handler, MessageServerHandler)

    async def protected_target_connected(self, target: VettedPilotTarget) -> bool:
        if not self.protected_ingress_enabled() or target.restart_count is None:
            return False
        try:
            connection = await BoundWorkspaceTunnel.bind(self._handler, target)
            await connection.require_current(self._handler)
        except OSError:
            return False
        return True

    async def prepare(
        self,
        identity: NativeWorkspaceRouteIdentity,
        target: VettedPilotTarget,
        body: dict,
    ) -> PreparedNativeDispatch | None:
        if (
            self._enabled is not True
            or target.restart_count is None
            or set(body) - _SUPPORTED
            or body.get("temperature", 0) != 0
            or body.get("stream", False) is not False
        ):
            return None

        try:
            frame = WorkspacePrepareFrame(
                operation=identity.operation_id,
                attempt=uuid4(),
                model_id=target.active_target.model_id,
                instance_id=target.model_instance_id,
                worker_id=target.worker_id,
                restart_count=target.restart_count,
                messages=body.get("messages"),
                max_tokens=body.get("max_tokens"),
            )
        except ValueError:
            return None
        async with async_session() as session:
            worker = await Worker.one_by_id(session, target.worker_id, refresh=True)
            if (
                worker is None
                or worker.deleted_at is not None
                or worker.system_principal_id != target.worker_principal_id
                or worker.worker_uuid != target.worker_uuid
                or worker.ip != target.target_ip
                or not 0 < worker.port < 65536
                or not worker.token
            ):
                return None
            management_port, token = worker.port, worker.token
        connection = await BoundWorkspaceTunnel.bind(
            self._handler, replace(target, target_port=management_port)
        )
        headers = [("Authorization", "Bearer " + token)]
        result = await self._exchange(
            connection,
            "/v2/workspace-worker/prepare",
            headers,
            frame.model_dump_json().encode(),
        )
        if result[0] != 200:
            return None
        prepared = _read_prepared(result[2], frame)
        if prepared is None:
            return None
        prompt, payload, alias, inputs = prepared
        attempt = PilotAttempt(identity.operation_id, frame.attempt, target, alias)
        bound = EnforcedChatTokenBound(
            attempt,
            sha256(prompt.encode()).digest(),
            inputs,
            frame.max_tokens,
            sha256(payload).digest(),
        )

        async def dispatch() -> ObservedWorkerReply:
            registry = f"model-{frame.model_id}-{frame.instance_id}.static"
            status, response_headers, response = await self._exchange(
                connection,
                "/v1/chat/completions",
                [
                    *headers,
                    ("X-GPUStack-Model-Instance", registry),
                    ("X-GPUStack-Protected-Attempt", str(frame.attempt)),
                ],
                payload,
            )
            attested = response_headers.get(b"x-gpustack-completed-attempt", b"")
            return ObservedWorkerReply(
                attempt.attempt_id,
                target,
                attested == str(frame.attempt).encode(),
                status,
                response_headers.get(b"content-type", b"").decode("ascii"),
                response,
            )

        return PreparedNativeDispatch(attempt, prompt, bound, dispatch)

    async def _exchange(self, connection, path, headers, payload):
        if len(payload) > _LIMIT:
            raise ConnectionError("Workspace request is too large")
        try:
            async with connection.open(self._handler) as tunnel:
                return await _read_http(tunnel, path, headers, payload)
        except (h11.ProtocolError, UnicodeError) as exc:
            raise ConnectionError("Worker exchange is incomplete") from exc


def _read_prepared(raw: bytes, frame: WorkspacePrepareFrame):
    try:
        value = json.loads(raw)
        data = value["payload"].encode()
        prompt, alias, inputs = value["prompt"], value["model"], value["input_tokens"]
        if (
            value["operation"] != str(frame.operation)
            or value["attempt"] != str(frame.attempt)
            or type(inputs) is not int
            or not 0 < inputs <= 1024 - frame.max_tokens
            or value["max_tokens"] != frame.max_tokens
            or sha256(data).hexdigest() != value["payload_digest"]
            or not isinstance(prompt, str)
            or not prompt
            or not isinstance(alias, str)
            or not alias
        ):
            return None
        return prompt, data, alias, inputs
    except (ValueError, KeyError, AttributeError, TypeError):
        return None


async def _read_http(tunnel, path, headers, payload):
    client = h11.Connection(h11.CLIENT)
    await tunnel.write(
        client.send(
            h11.Request(
                method="POST",
                target=path,
                headers=[
                    ("Host", "localhost"),
                    ("Connection", "close"),
                    ("Content-Type", "application/json"),
                    ("Content-Length", str(len(payload))),
                    *headers,
                ],
            )
        )
        + client.send(h11.Data(data=payload))
        + client.send(h11.EndOfMessage())
    )
    body = bytearray()
    response = None
    while True:
        event = client.next_event()
        if event is h11.NEED_DATA:
            client.receive_data(await tunnel.read(16384, timeout=15))
        elif isinstance(event, h11.Response):
            response = event
        elif isinstance(event, h11.Data):
            body.extend(event.data)
            if len(body) > _LIMIT:
                raise ConnectionError("Worker response is too large")
        elif isinstance(event, h11.EndOfMessage) and response is not None:
            return response.status_code, dict(response.headers), bytes(body)
        else:
            raise ConnectionError("Worker exchange is incomplete")
