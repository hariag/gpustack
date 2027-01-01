"""Sliding-window inference rate limiter with Redis Lua and local fallback."""

from collections import deque
from dataclasses import dataclass, field
import logging
import threading
import time
from typing import Deque, Dict, List, Optional, Tuple

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.schemas.quotas import QuotaScopeEnum, policy_applies_to_owner
from tokenflash.schemas.rate_limits import RateLimitPolicy
from tokenflash.server.cache import delete_cache_by_key, register_key_invalidation_hook

logger = logging.getLogger(__name__)

RATE_LIMIT_CACHE_KEY = "rate_limit"
_CACHE_TTL_SECONDS = 60.0
_WINDOW_SECONDS = 60.0

_REDIS_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local cost = tonumber(ARGV[4])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count + cost > limit then
    return {0, math.max(0, limit - count)}
end
for i = 1, cost do
    redis.call('ZADD', key, now, tostring(now) .. ':' .. tostring(math.random(1000000)))
end
redis.call('EXPIRE', key, math.ceil(window) + 5)
return {1, math.max(0, limit - count - cost)}
"""


@dataclass
class RateLimitPolicyEntry:
    policy_id: int
    owner_principal_id: Optional[int]
    scope_type: str
    scope_id: int
    model_route_id: int
    rpm: Optional[int]
    tpm: Optional[int]
    max_concurrent_requests: Optional[int]
    window_seconds: int = 60


@dataclass
class RateLimitSnapshot:
    loaded_at: float
    entries: List[RateLimitPolicyEntry] = field(default_factory=list)

    @property
    def has_active_policies(self) -> bool:
        return bool(self.entries)


@dataclass
class RateLimitDecision:
    allowed: bool
    policy_id: Optional[int] = None
    limit: Optional[int] = None
    remaining: Optional[int] = None
    token_limit: Optional[int] = None
    token_remaining: Optional[int] = None
    retry_after_seconds: int = 0
    reason: str = ""
    distributed: bool = False

    def headers(self) -> Dict[str, str]:
        hdrs: Dict[str, str] = {}
        if self.limit is not None:
            hdrs["X-RateLimit-Limit-Requests"] = str(self.limit)
        if self.remaining is not None:
            hdrs["X-RateLimit-Remaining-Requests"] = str(max(0, self.remaining))
        if self.token_limit is not None:
            hdrs["X-RateLimit-Limit-Tokens"] = str(self.token_limit)
        if self.token_remaining is not None:
            hdrs["X-RateLimit-Remaining-Tokens"] = str(max(0, self.token_remaining))
        if not self.allowed and self.retry_after_seconds > 0:
            hdrs["Retry-After"] = str(self.retry_after_seconds)
        return hdrs


class InProcessSlidingWindowLimiter:
    """Thread-safe in-process sliding-window fallback (non-distributed)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[str, Deque[float]] = {}
        self._concurrency: Dict[str, int] = {}

    def allow(
        self, key: str, limit: int, cost: int = 1, window: float = _WINDOW_SECONDS
    ) -> Tuple[bool, int, int]:
        now = time.monotonic()
        cutoff = now - window
        with self._lock:
            dq = self._buckets.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            used = len(dq)
            if used + cost > limit:
                oldest = dq[0] if dq else now
                retry = max(1, int((oldest + window) - now) + 1)
                return False, max(0, limit - used), retry
            for _ in range(max(1, cost)):
                dq.append(now)
            return True, max(0, limit - (used + cost)), 0

    def acquire_concurrency(self, key: str, limit: int) -> bool:
        with self._lock:
            current = self._concurrency.get(key, 0)
            if current >= limit:
                return False
            self._concurrency[key] = current + 1
            return True

    def release_concurrency(self, key: str) -> None:
        with self._lock:
            current = self._concurrency.get(key, 0)
            if current <= 1:
                self._concurrency.pop(key, None)
            else:
                self._concurrency[key] = current - 1

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._concurrency.clear()


_cached_snapshot: Optional[RateLimitSnapshot] = None
_local_limiter = InProcessSlidingWindowLimiter()
_redis_client = None


def invalidate_rate_limit_cache() -> None:
    global _cached_snapshot
    _cached_snapshot = None


register_key_invalidation_hook(RATE_LIMIT_CACHE_KEY, invalidate_rate_limit_cache)


async def broadcast_rate_limit_invalidation() -> None:
    invalidate_rate_limit_cache()
    await delete_cache_by_key(_key=RATE_LIMIT_CACHE_KEY)


def get_cached_rate_limit_snapshot_sync() -> Optional[RateLimitSnapshot]:
    snap = _cached_snapshot
    if snap is None:
        return None
    if time.monotonic() - snap.loaded_at > _CACHE_TTL_SECONDS:
        return None
    return snap


def is_distributed_rate_limit_enabled() -> bool:
    return _redis_client is not None


def reset_local_rate_limiter() -> None:
    _local_limiter.reset()


def configure_redis_rate_limiter(redis_url: Optional[str]) -> bool:
    """Lazily initialize optional Redis client (supports ``rediss://`` and auth)."""
    global _redis_client
    if not redis_url:
        _redis_client = None
        return False
    try:
        import redis.asyncio as aioredis

        _redis_client = aioredis.from_url(redis_url, decode_responses=True)
        return True
    except ImportError:
        logger.warning(
            "redis package not installed; rate limiting falls back to in-process mode"
        )
        _redis_client = None
        return False


async def refresh_rate_limit_cache(session: AsyncSession) -> RateLimitSnapshot:
    global _cached_snapshot
    rows = (
        await session.exec(
            select(RateLimitPolicy).where(
                RateLimitPolicy.deleted_at.is_(None),
                RateLimitPolicy.enabled.is_(True),
            )
        )
    ).all()
    entries = [
        RateLimitPolicyEntry(
            policy_id=row.id,
            owner_principal_id=row.owner_principal_id,
            scope_type=row.scope_type,
            scope_id=row.scope_id,
            model_route_id=row.model_route_id,
            rpm=row.rpm,
            tpm=row.tpm,
            max_concurrent_requests=row.max_concurrent_requests,
            window_seconds=int(getattr(row, "window_seconds", 60) or 60),
        )
        for row in rows
        if row.id is not None
    ]
    snap = RateLimitSnapshot(loaded_at=time.monotonic(), entries=entries)
    _cached_snapshot = snap
    return snap


def _match_policies(
    snap: RateLimitSnapshot,
    *,
    org_id: Optional[int],
    user_id: Optional[int],
    api_key_id: Optional[int],
    model_route_id: Optional[int],
) -> List[RateLimitPolicyEntry]:
    scopes = set()
    if org_id is not None:
        scopes.add((QuotaScopeEnum.ORGANIZATION.value, org_id))
    if user_id is not None:
        scopes.add((QuotaScopeEnum.USER.value, user_id))
    if api_key_id is not None:
        scopes.add((QuotaScopeEnum.API_KEY.value, api_key_id))
    if model_route_id is not None:
        scopes.add((QuotaScopeEnum.MODEL_ROUTE.value, model_route_id))
    if not scopes:
        return []
    matched = []
    for entry in snap.entries:
        if not policy_applies_to_owner(
            entry.owner_principal_id, org_id, entry.scope_type
        ):
            continue
        if (entry.scope_type, entry.scope_id) not in scopes:
            continue
        if entry.model_route_id != 0 and entry.model_route_id != model_route_id:
            continue
        matched.append(entry)
    return matched


def check_rate_limit_sync(
    *,
    org_id: Optional[int] = None,
    user_id: Optional[int] = None,
    api_key_id: Optional[int] = None,
    model_route_id: Optional[int] = None,
) -> RateLimitDecision:
    """Zero-DB-query RPM check against cached policies and in-process limiter."""
    snap = get_cached_rate_limit_snapshot_sync()
    if snap is None or not snap.has_active_policies:
        return RateLimitDecision(allowed=True)
    matched = _match_policies(
        snap,
        org_id=org_id,
        user_id=user_id,
        api_key_id=api_key_id,
        model_route_id=model_route_id,
    )
    if not matched:
        return RateLimitDecision(allowed=True)
    tightest = RateLimitDecision(allowed=True)
    for entry in matched:
        if entry.rpm is None:
            continue
        key = f"rl:rpm:{entry.policy_id}"
        allowed, remaining, retry_after = _local_limiter.allow(key, entry.rpm, cost=1)
        if not allowed:
            return RateLimitDecision(
                allowed=False,
                policy_id=entry.policy_id,
                limit=entry.rpm,
                remaining=remaining,
                retry_after_seconds=retry_after,
                reason="rate_limit_exceeded",
                distributed=False,
            )
        if tightest.remaining is None or remaining < tightest.remaining:
            tightest = RateLimitDecision(
                allowed=True,
                policy_id=entry.policy_id,
                limit=entry.rpm,
                remaining=remaining,
                distributed=False,
            )
    return tightest


def acquire_concurrency_limit(
    *,
    org_id: Optional[int] = None,
    user_id: Optional[int] = None,
    api_key_id: Optional[int] = None,
    model_route_id: Optional[int] = None,
) -> tuple[RateLimitDecision, List[str]]:
    """Acquire per-policy concurrency slots; returns ``(decision, acquired_keys)``."""
    snap = get_cached_rate_limit_snapshot_sync()
    if snap is None or not snap.has_active_policies:
        return RateLimitDecision(allowed=True), []
    matched = _match_policies(
        snap,
        org_id=org_id,
        user_id=user_id,
        api_key_id=api_key_id,
        model_route_id=model_route_id,
    )
    acquired: List[str] = []
    for entry in matched:
        if entry.max_concurrent_requests is None:
            continue
        key = f"rl:conc:{entry.policy_id}"
        if not _local_limiter.acquire_concurrency(key, entry.max_concurrent_requests):
            release_concurrency_limit(acquired)
            return (
                RateLimitDecision(
                    allowed=False,
                    policy_id=entry.policy_id,
                    limit=entry.max_concurrent_requests,
                    remaining=0,
                    retry_after_seconds=1,
                    reason="concurrency_limit_exceeded",
                    distributed=False,
                ),
                [],
            )
        acquired.append(key)
    return RateLimitDecision(allowed=True), acquired


def release_concurrency_limit(acquired_keys: List[str]) -> None:
    """Release concurrency slots previously acquired by ``acquire_concurrency_limit``."""
    for key in acquired_keys:
        _local_limiter.release_concurrency(key)


def record_token_usage_for_rate_limits(
    *,
    tokens: int,
    org_id: Optional[int] = None,
    user_id: Optional[int] = None,
    api_key_id: Optional[int] = None,
    model_route_id: Optional[int] = None,
) -> int:
    """Charge actual completed tokens into matching local TPM sliding windows."""
    if tokens <= 0:
        return 0
    snap = get_cached_rate_limit_snapshot_sync()
    if snap is None or not snap.has_active_policies:
        return 0
    matched = _match_policies(
        snap,
        org_id=org_id,
        user_id=user_id,
        api_key_id=api_key_id,
        model_route_id=model_route_id,
    )
    now = time.monotonic()
    recorded = 0
    for entry in matched:
        if entry.tpm is None:
            continue
        key = f"rl:tpm:{entry.policy_id}"
        window = float(entry.window_seconds or _WINDOW_SECONDS)
        cutoff = now - window
        with _local_limiter._lock:
            dq = _local_limiter._buckets.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            # Cap per-call append to keep memory bounded on very large limits.
            for _ in range(min(tokens, entry.tpm + 1)):
                dq.append(now)
        recorded += 1
    return recorded


async def check_rate_limit(
    *,
    org_id: Optional[int] = None,
    user_id: Optional[int] = None,
    api_key_id: Optional[int] = None,
    model_route_id: Optional[int] = None,
    estimated_tokens: int = 0,
    redis_client=None,
) -> RateLimitDecision:
    """Check RPM and TPM using Redis Lua when available, else local limiter."""
    snap = get_cached_rate_limit_snapshot_sync()
    if snap is None or not snap.has_active_policies:
        return RateLimitDecision(allowed=True)
    matched = _match_policies(
        snap,
        org_id=org_id,
        user_id=user_id,
        api_key_id=api_key_id,
        model_route_id=model_route_id,
    )
    if not matched:
        return RateLimitDecision(allowed=True)
    client = redis_client if redis_client is not None else _redis_client
    distributed = client is not None
    tightest = RateLimitDecision(allowed=True, distributed=distributed)
    for entry in matched:
        window = float(entry.window_seconds or _WINDOW_SECONDS)
        checks = []
        if entry.rpm is not None:
            checks.append(("rpm", f"rl:rpm:{entry.policy_id}", entry.rpm, 1))
        if entry.tpm is not None:
            cost = max(0, estimated_tokens)
            checks.append(("tpm", f"rl:tpm:{entry.policy_id}", entry.tpm, cost))
        for kind, key, limit, cost in checks:
            if client is not None:
                res = await client.eval(
                    _REDIS_SLIDING_WINDOW_LUA,
                    1,
                    key,
                    time.time(),
                    window,
                    limit,
                    cost,
                )
                allowed = bool(int(res[0]))
                remaining = int(res[1])
                retry_after = 0 if allowed else max(1, int(window))
            else:
                if kind == "tpm" and cost == 0:
                    now = time.monotonic()
                    cutoff = now - window
                    with _local_limiter._lock:
                        dq = _local_limiter._buckets.setdefault(key, deque())
                        while dq and dq[0] <= cutoff:
                            dq.popleft()
                        used = len(dq)
                        allowed = used < limit
                        remaining = max(0, limit - used)
                        retry_after = (
                            0
                            if allowed
                            else max(
                                1, int(((dq[0] if dq else now) + window) - now) + 1
                            )
                        )
                else:
                    allowed, remaining, retry_after = _local_limiter.allow(
                        key, limit, cost=cost, window=window
                    )
            if not allowed:
                if kind == "tpm":
                    return RateLimitDecision(
                        allowed=False,
                        policy_id=entry.policy_id,
                        token_limit=limit,
                        token_remaining=remaining,
                        retry_after_seconds=retry_after,
                        reason="token_rate_limit_exceeded",
                        distributed=distributed,
                    )
                return RateLimitDecision(
                    allowed=False,
                    policy_id=entry.policy_id,
                    limit=limit,
                    remaining=remaining,
                    retry_after_seconds=retry_after,
                    reason="rate_limit_exceeded",
                    distributed=distributed,
                )
            if kind == "tpm":
                if (
                    tightest.token_remaining is None
                    or remaining < tightest.token_remaining
                ):
                    tightest.token_limit = limit
                    tightest.token_remaining = remaining
            elif tightest.remaining is None or remaining < tightest.remaining:
                tightest.policy_id = entry.policy_id
                tightest.limit = limit
                tightest.remaining = remaining
    return tightest
