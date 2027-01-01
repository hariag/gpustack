"""Redis-backed distributed Coordinator using atomic leases and Pub/Sub."""

import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import json
import logging
import socket
from typing import Any, Optional

from sqlmodel import select

from tokenflash.schemas.ha import HALease
from tokenflash.server.coordinator.base import Coordinator, Event
from tokenflash.server.db import async_session

logger = logging.getLogger(__name__)

_RENEW_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("pexpire", KEYS[1], ARGV[2])
else
    return 0
end
"""

_RELEASE_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""

_CHANNEL_PREFIX = "tokenflash:events:"


class RedisCoordinator(Coordinator):
    """Distributed coordinator backed by Redis leases and Pub/Sub channels."""

    def __init__(
        self,
        config: Any,
        *,
        lease_name: str = "tokenflash_control_plane_leader",
        instance_id: Optional[str] = None,
        leader_election_ttl: int = 30,
        leader_election_renew_interval: int = 10,
        redis_client: Any = None,
    ):
        super().__init__(
            config,
            leader_election_ttl=leader_election_ttl,
            leader_election_renew_interval=leader_election_renew_interval,
        )
        self._lease_name = lease_name
        self._lock_key = f"tokenflash:leader:{lease_name}"
        self._instance_id = (
            instance_id
            or getattr(config, "ha_instance_id", None)
            or getattr(config, "server_id", None)
            or socket.gethostname()
        )
        self._hostname = socket.gethostname()
        self._client = redis_client
        self._owns_client = redis_client is None
        self._pubsub: Any = None
        self._listen_task: Optional[asyncio.Task] = None
        self._stopped = False

    @property
    def instance_id(self) -> str:
        return self._instance_id

    def _build_client(self) -> Any:
        redis_url = getattr(self._config, "redis_url", None)
        if not redis_url:
            raise RuntimeError(
                "redis_url must be configured when coordinator_backend='redis'"
            )
        try:
            import redis.asyncio as aioredis
        except ImportError as exc:
            raise RuntimeError(
                "Install the 'redis' package to use coordinator_backend='redis'"
            ) from exc
        return aioredis.from_url(redis_url, decode_responses=True)

    async def start(self) -> None:
        self._stopped = False
        if self._client is None:
            self._client = self._build_client()
        self._pubsub = self._client.pubsub()
        await self._pubsub.psubscribe(f"{_CHANNEL_PREFIX}*")
        self._listen_task = asyncio.create_task(self._listen_loop())

    async def stop(self) -> None:
        self._stopped = True
        if self._listen_task is not None:
            self._listen_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._listen_task
            self._listen_task = None
        await self.release_leadership()
        if self._pubsub is not None:
            with suppress(Exception):
                await self._pubsub.close()
            self._pubsub = None
        if self._owns_client and self._client is not None:
            with suppress(Exception):
                await self._client.aclose()
            self._client = None

    async def _listen_loop(self) -> None:
        while not self._stopped and self._pubsub is not None:
            try:
                message = await self._pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=1.0
                )
                if not message or message.get("type") not in ("pmessage", "message"):
                    continue
                raw = message.get("data")
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8")
                envelope = json.loads(raw)
                if envelope.get("sender") == self._instance_id:
                    continue
                self._notify_local_subscribers(
                    envelope["channel"], Event.from_dict(envelope["event"])
                )
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning(
                    "Redis coordinator listener error (%s)", type(exc).__name__
                )
                await asyncio.sleep(1.0)

    async def _record_lease(self, ttl: int, *, acquire: bool) -> None:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        expires_at = now + timedelta(seconds=ttl)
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
                row.expires_at = expires_at
                session.add(row)
            await session.commit()

    async def acquire_leadership(self, ttl: int) -> bool:
        try:
            acquired = await self._client.set(
                self._lock_key, self._instance_id, nx=True, px=ttl * 1000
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
                "Redis leadership acquisition failed (%s)", type(exc).__name__
            )
            self._set_leader(False)
            return False

    async def renew_leadership(self, ttl: int) -> bool:
        try:
            renewed = await self._client.eval(
                _RENEW_LUA, 1, self._lock_key, self._instance_id, ttl * 1000
            )
            if not renewed:
                self._set_leader(False)
                return False
            with suppress(Exception):
                await self._record_lease(ttl, acquire=False)
            return True
        except Exception as exc:
            logger.error("Redis leadership renewal failed (%s)", type(exc).__name__)
            self._set_leader(False)
            return False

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

    async def release_leadership(self) -> None:
        was_leader = self.is_leader()
        self._set_leader(False)
        if self._client is not None:
            with suppress(Exception):
                await self._client.eval(
                    _RELEASE_LUA, 1, self._lock_key, self._instance_id
                )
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
        await self._client.publish(f"{_CHANNEL_PREFIX}{channel}", payload)
