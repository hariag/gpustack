"""Internal transport for the disabled single-instance organization pilot."""

import asyncio
import uuid
from ipaddress import ip_address
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator

from tokenflash.api.workspace_worker_binding import VettedPilotTarget
from tokenflash.schemas.workers import Worker
from tokenflash.websocket_proxy.connection import TunnelConnection
from tokenflash.websocket_proxy.message_server import (
    LocalClientConnection,
    MessageServerHandler,
)


@dataclass(frozen=True)
class BoundWorkspaceTunnel:
    target: VettedPilotTarget
    connection: LocalClientConnection

    @classmethod
    async def bind(
        cls, handler: MessageServerHandler, target: VettedPilotTarget
    ) -> "BoundWorkspaceTunnel":
        if target.reverse_tunnel is not True:
            raise ConnectionError("Target was not vetted for a reverse tunnel")
        try:
            client_id = uuid.UUID(target.worker_uuid)
        except ValueError as exc:
            raise ConnectionError("Worker has no tunnel identity") from exc
        connection = await handler.local_client_connection(client_id)
        if connection is None:
            raise ConnectionError("Worker has no local tunnel")
        scope = getattr(connection.manager.websocket, "scope", {})
        worker = scope.get("worker")
        user = scope.get("user")
        try:
            registered_ip = (
                str(ip_address(worker.ip)) if isinstance(worker, Worker) else None
            )
        except ValueError:
            registered_ip = None
        if (
            not isinstance(worker, Worker)
            or worker.id != target.worker_id
            or worker.system_principal_id != target.worker_principal_id
            or worker.worker_uuid != target.worker_uuid
            or registered_ip != target.target_ip
            or getattr(user, "id", None) != target.worker_principal_id
        ):
            raise ConnectionError("Tunnel identity does not match assigned Worker")
        return cls(target, connection)

    async def require_current(self, handler: MessageServerHandler) -> None:
        if (
            await handler.local_client_connection(self.connection.client_id)
            != self.connection
        ):
            raise ConnectionError("Worker tunnel changed")

    @asynccontextmanager
    async def open(
        self, handler: MessageServerHandler
    ) -> AsyncIterator[TunnelConnection]:
        await self.require_current(handler)
        host = self.target.target_ip
        if ":" in host:
            host = f"[{host}]"
        manager = self.connection.manager
        conn = await manager.connect(f"tcp://{host}:{self.target.target_port}")
        try:
            if not isinstance(conn, TunnelConnection):
                raise ConnectionError("Worker connection was not tunneled")
            await self.require_current(handler)
            yield conn
            await self.require_current(handler)
        finally:
            # The connection is not reusable, even for the same Worker. Do not pop
            # from a replacement manager if a reconnect already occurred.
            if isinstance(conn, TunnelConnection):
                if manager.pop_connection(conn.session_id) is conn:
                    await asyncio.wait_for(conn.close(), timeout=5)
            else:
                await asyncio.wait_for(conn.close(), timeout=5)
