"""PostgreSQL/openGauss distributed Coordinator using advisory locks and NOTIFY."""

import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import socket
import struct
from typing import Any, Awaitable, Callable, Optional

from sqlmodel import select

from tokenflash.schemas.ha import HALease
from tokenflash.server.coordinator.base import Coordinator, Event
from tokenflash.server.db import async_session

logger = logging.getLogger(__name__)

_EVENT_CHANNEL = "tokenflash_events"
_MAX_NOTIFY_BYTES = 7500


def advisory_lock_key(name: str) -> int:
    """Derive a deterministic signed 64-bit advisory lock key from a lease name."""
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    return struct.unpack(">q", digest[:8])[0]


def _normalize_pg_dsn(database_url: str) -> str:
    if database_url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + database_url[len("postgresql+asyncpg://") :]
    return database_url


class PostgresCoordinator(Coordinator):
    """Distributed coordinator backed by PostgreSQL advisory locks and LISTEN/NOTIFY."""

    def __init__(
        self,
        config: Any,
        *,
        lease_name: str = "tokenflash_control_plane_leader",
        instance_id: Optional[str] = None,
        leader_election_ttl: int = 30,
        leader_election_renew_interval: int = 10,
        connect_fn: Optional[Callable[[], Awaitable[Any]]] = None,
    ):
        super().__init__(
            config,
            leader_election_ttl=leader_election_ttl,
            leader_election_renew_interval=leader_election_renew_interval,
        )
        self._lease_name = lease_name
        self._lock_key = advisory_lock_key(lease_name)
        self._instance_id = (
            instance_id
            or getattr(config, "ha_instance_id", None)
            or getattr(config, "server_id", None)
            or socket.gethostname()
        )
        self._hostname = socket.gethostname()
        self._connect_fn = connect_fn
        self._lock_conn: Any = None
        self._listen_conn: Any = None
        self._listen_task: Optional[asyncio.Task] = None
        self._publish_lock = asyncio.Lock()
        self._stopped = False

    @property
    def instance_id(self) -> str:
        return self._instance_id

    async def _open_connection(self) -> Any:
        if self._connect_fn is not None:
            return await self._connect_fn()
        import asyncpg

        raw_url = self._config.get_database_url()
        return await asyncpg.connect(_normalize_pg_dsn(raw_url))

    async def start(self) -> None:
        self._stopped = False
        await self._start_listener()

    async def stop(self) -> None:
        self._stopped = True
        if self._listen_task is not None:
            self._listen_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._listen_task
            self._listen_task = None
        await self.release_leadership()
        await self._close_conn(self._listen_conn)
        self._listen_conn = None

    async def _close_conn(self, conn: Any) -> None:
        if conn is None:
            return
        with suppress(Exception):
            await conn.close()

    async def _start_listener(self) -> None:
        self._listen_conn = await self._open_connection()
        await self._listen_conn.add_listener(_EVENT_CHANNEL, self._on_notification)
        self._listen_task = asyncio.create_task(self._maintain_listener())

    async def _maintain_listener(self) -> None:
        backoff = 1.0
        while not self._stopped:
            await asyncio.sleep(backoff)
            if self._stopped:
                return
            if (
                self._listen_conn is not None
                and not getattr(self._listen_conn, "is_closed", lambda: False)()
            ):
                backoff = 1.0
                continue
            try:
                await self._close_conn(self._listen_conn)
                self._listen_conn = await self._open_connection()
                await self._listen_conn.add_listener(
                    _EVENT_CHANNEL, self._on_notification
                )
                backoff = 1.0
                logger.info("Reconnected PostgreSQL LISTEN/NOTIFY event bus")
                with suppress(Exception):
                    from tokenflash.server import cache as cache_module

                    await cache_module.cache.clear()
            except Exception as exc:
                logger.warning(
                    "Failed to reconnect PostgreSQL event listener (%s)",
                    type(exc).__name__,
                )
                backoff = min(backoff * 2.0, 30.0)

    def _on_notification(
        self, _conn: Any, _pid: int, _channel: str, payload: str
    ) -> None:
        try:
            envelope = json.loads(payload)
            if envelope.get("sender") == self._instance_id:
                return
            channel = envelope["channel"]
            event = Event.from_dict(envelope["event"])
        except Exception:
            logger.warning("Ignored malformed PostgreSQL coordinator notification")
            return
        self._notify_local_subscribers(channel, event)

    async def _record_lease(self, ttl: int, *, acquire: bool) -> None:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        expires_at = now + timedelta(seconds=ttl)
        advertise = None
        if hasattr(self._config, "get_advertise_address"):
            with suppress(Exception):
                advertise = self._config.get_advertise_address()
        async with async_session() as session:
            row = (
                await session.exec(
                    select(HALease).where(HALease.name == self._lease_name)
                )
            ).first()
            if row is None:
                session.add(
                    HALease(
                        name=self._lease_name,
                        leader_id=self._instance_id,
                        hostname=self._hostname,
                        advertise_url=advertise,
                        term=1,
                        acquired_at=now,
                        expires_at=expires_at,
                    )
                )
            else:
                if acquire and row.leader_id != self._instance_id:
                    row.term = (row.term or 0) + 1
                    row.acquired_at = now
                row.leader_id = self._instance_id
                row.hostname = self._hostname
                row.advertise_url = advertise
                row.expires_at = expires_at
                session.add(row)
            await session.commit()

    async def _clear_lease(self) -> None:
        async with async_session() as session:
            row = (
                await session.exec(
                    select(HALease).where(
                        HALease.name == self._lease_name,
                        HALease.leader_id == self._instance_id,
                    )
                )
            ).first()
            if row is not None:
                await session.delete(row)
                await session.commit()

    async def acquire_leadership(self, ttl: int) -> bool:
        try:
            if (
                self._lock_conn is None
                or getattr(self._lock_conn, "is_closed", lambda: False)()
            ):
                self._lock_conn = await self._open_connection()
            acquired = bool(
                await self._lock_conn.fetchval(
                    "SELECT pg_try_advisory_lock($1)", self._lock_key
                )
            )
            if not acquired:
                self._set_leader(False)
                return False
            with suppress(Exception):
                await self._record_lease(ttl, acquire=True)
            self._set_leader(True)
            return True
        except Exception as exc:
            logger.warning(
                "PostgreSQL leadership acquisition failed (%s)", type(exc).__name__
            )
            await self._close_conn(self._lock_conn)
            self._lock_conn = None
            self._set_leader(False)
            return False

    async def renew_leadership(self, ttl: int) -> bool:
        if not self.is_leader() or self._lock_conn is None:
            self._set_leader(False)
            return False
        if getattr(self._lock_conn, "is_closed", lambda: False)():
            self._set_leader(False)
            return False
        try:
            alive = await self._lock_conn.fetchval("SELECT 1")
            if alive != 1:
                self._set_leader(False)
                return False
            await self._record_lease(ttl, acquire=False)
            return True
        except Exception as exc:
            logger.error(
                "PostgreSQL leadership renewal failed (%s)", type(exc).__name__
            )
            await self._close_conn(self._lock_conn)
            self._lock_conn = None
            self._set_leader(False)
            return False

    async def release_leadership(self) -> None:
        was_leader = self.is_leader()
        conn = self._lock_conn
        self._lock_conn = None
        self._set_leader(False)
        if conn is not None:
            with suppress(Exception):
                await conn.fetchval("SELECT pg_advisory_unlock($1)", self._lock_key)
            await self._close_conn(conn)
        if was_leader:
            with suppress(Exception):
                await self._clear_lease()

    async def publish(self, channel: str, event: Event) -> None:
        envelope = {
            "sender": self._instance_id,
            "channel": channel,
            "event": event.to_dict(),
        }
        payload = json.dumps(envelope, separators=(",", ":"))
        if len(payload.encode("utf-8")) > _MAX_NOTIFY_BYTES:
            logger.warning(
                "Skipping oversized PostgreSQL notification on channel=%s", channel
            )
            return
        conn = self._listen_conn
        if conn is None or getattr(conn, "is_closed", lambda: False)():
            conn = await self._open_connection()
            try:
                await conn.execute("SELECT pg_notify($1, $2)", _EVENT_CHANNEL, payload)
            finally:
                await self._close_conn(conn)
            return
        async with self._publish_lock:
            await conn.execute("SELECT pg_notify($1, $2)", _EVENT_CHANNEL, payload)
