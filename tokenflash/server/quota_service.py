"""Hierarchical resource quota service, reservation state machine, and reconciler."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Dict, List, Optional, Tuple

from sqlalchemy import JSON, func, type_coerce
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.api.exceptions import ConflictException
from tokenflash.schemas.quotas import (
    QuotaActionEnum,
    QuotaPeriodEnum,
    QuotaPolicy,
    QuotaReservation,
    QuotaReservationStatusEnum,
    QuotaResourceEnum,
    QuotaScopeEnum,
    QuotaUsageCounter,
    policy_applies_to_owner,
)
from tokenflash.server.cache import delete_cache_by_key, register_key_invalidation_hook

logger = logging.getLogger(__name__)

QUOTA_CACHE_KEY = "quota"
_CACHE_TTL_SECONDS = 60.0
_DEFAULT_RESERVATION_TTL_SECONDS = 300
_RECONCILE_INTERVAL_SECONDS = 30.0
MAX_OVERSHOOT_NOTE = (
    "Higress gateway token quotas are eventually consistent; overshoot is "
    "bounded by the metrics flush interval (max ~2% or one flush batch)."
)

# Parent-to-child scope hierarchy for allocation bounds.
_CHILD_SCOPES_OF_ORG = (
    QuotaScopeEnum.USER.value,
    QuotaScopeEnum.API_KEY.value,
    QuotaScopeEnum.MODEL_ROUTE.value,
)


@dataclass
class QuotaPolicySnapshotEntry:
    policy_id: int
    owner_principal_id: Optional[int]
    scope_type: str
    scope_id: int
    resource_type: str
    period: str
    model_route_id: int
    limit_value: int
    action: str
    warn_threshold_pct: int
    critical_threshold_pct: int
    used_value: int = 0
    reserved_value: int = 0
    period_key: str = ""


@dataclass
class QuotaSnapshot:
    loaded_at: float
    entries: List[QuotaPolicySnapshotEntry] = field(default_factory=list)

    @property
    def has_active_policies(self) -> bool:
        return bool(self.entries)


@dataclass
class QuotaCheckDecision:
    allowed: bool
    policy_id: Optional[int] = None
    remaining: Optional[int] = None
    limit_value: Optional[int] = None
    period_key: str = ""
    reset_at: Optional[datetime] = None
    reason: str = ""
    action: str = QuotaActionEnum.BLOCK.value

    def headers(self) -> Dict[str, str]:
        hdrs: Dict[str, str] = {}
        if self.remaining is not None:
            hdrs["X-TokenFlash-Quota-Remaining"] = str(max(0, self.remaining))
        if self.reset_at is not None:
            hdrs["X-TokenFlash-Quota-Reset"] = str(int(self.reset_at.timestamp()))
        return hdrs


_cached_snapshot: Optional[QuotaSnapshot] = None


def invalidate_quota_cache() -> None:
    global _cached_snapshot
    _cached_snapshot = None


register_key_invalidation_hook(QUOTA_CACHE_KEY, invalidate_quota_cache)


async def broadcast_quota_invalidation() -> None:
    invalidate_quota_cache()
    await delete_cache_by_key(_key=QUOTA_CACHE_KEY)


def get_cached_quota_snapshot_sync() -> Optional[QuotaSnapshot]:
    snap = _cached_snapshot
    if snap is None:
        return None
    if time.monotonic() - snap.loaded_at > _CACHE_TTL_SECONDS:
        return None
    return snap


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def current_period_key(period: str, now: Optional[datetime] = None) -> str:
    """Return canonical UTC period key for a quota period."""
    ts = now or _utc_now()
    if period == QuotaPeriodEnum.DAILY.value:
        return ts.strftime("%Y-%m-%d")
    if period == QuotaPeriodEnum.MONTHLY.value:
        return ts.strftime("%Y-%m")
    if period == QuotaPeriodEnum.CONCURRENT.value:
        return "concurrent"
    return "total"


def period_reset_time(
    period: str, now: Optional[datetime] = None
) -> Optional[datetime]:
    """Return next UTC reset instant for rolling calendar periods."""
    ts = now or _utc_now()
    if period == QuotaPeriodEnum.DAILY.value:
        next_day = ts.date() + timedelta(days=1)
        return datetime(
            next_day.year, next_day.month, next_day.day, tzinfo=timezone.utc
        )
    if period == QuotaPeriodEnum.MONTHLY.value:
        year = ts.year + (1 if ts.month == 12 else 0)
        month = 1 if ts.month == 12 else ts.month + 1
        return datetime(year, month, 1, tzinfo=timezone.utc)
    return None


def compute_utilization(
    limit_value: int, used_value: int, reserved_value: int
) -> float:
    if limit_value <= 0:
        return 100.0 if (used_value + reserved_value) > 0 else 0.0
    return round(((used_value + reserved_value) / limit_value) * 100.0, 2)


async def refresh_quota_cache(session: AsyncSession) -> QuotaSnapshot:
    """Reload enabled quota policies and their current-period counters."""
    global _cached_snapshot
    now = _utc_now()
    policies = (
        await session.exec(
            select(QuotaPolicy).where(
                QuotaPolicy.deleted_at.is_(None),
                QuotaPolicy.enabled.is_(True),
            )
        )
    ).all()
    entries: List[QuotaPolicySnapshotEntry] = []
    if policies:
        policy_ids = [p.id for p in policies if p.id is not None]
        counters = (
            await session.exec(
                select(QuotaUsageCounter).where(
                    QuotaUsageCounter.policy_id.in_(policy_ids),
                    QuotaUsageCounter.deleted_at.is_(None),
                )
            )
        ).all()
        counter_map: Dict[Tuple[int, str], QuotaUsageCounter] = {
            (c.policy_id, c.period_key): c for c in counters
        }
        for policy in policies:
            if policy.id is None:
                continue
            pkey = current_period_key(policy.period, now)
            counter = counter_map.get((policy.id, pkey))
            entries.append(
                QuotaPolicySnapshotEntry(
                    policy_id=policy.id,
                    owner_principal_id=policy.owner_principal_id,
                    scope_type=policy.scope_type,
                    scope_id=policy.scope_id,
                    resource_type=policy.resource_type,
                    period=policy.period,
                    model_route_id=policy.model_route_id,
                    limit_value=policy.limit_value,
                    action=policy.action,
                    warn_threshold_pct=policy.warn_threshold_pct,
                    critical_threshold_pct=policy.critical_threshold_pct,
                    used_value=counter.used_value if counter else 0,
                    reserved_value=counter.reserved_value if counter else 0,
                    period_key=pkey,
                )
            )
    snap = QuotaSnapshot(loaded_at=time.monotonic(), entries=entries)
    _cached_snapshot = snap
    return snap


async def validate_hierarchy_bounds(
    session: AsyncSession,
    *,
    scope_type: str,
    scope_id: int,
    owner_principal_id: Optional[int],
    resource_type: str,
    period: str,
    model_route_id: int,
    limit_value: int,
    exclude_policy_id: Optional[int] = None,
) -> None:
    """Enforce child <= parent organization quota invariants.

    - Creating/updating a child scope (user/api_key/model_route) must not exceed
      its owning organization's active policy cap for the same resource/period.
    - Lowering an organization policy cap below the maximum active child cap
      (or sum of child user/api_key caps for the same resource/period) raises 409.
    """
    if scope_type == QuotaScopeEnum.ORGANIZATION.value:
        stmt = select(QuotaPolicy).where(
            QuotaPolicy.owner_principal_id == scope_id,
            QuotaPolicy.scope_type.in_(_CHILD_SCOPES_OF_ORG),
            QuotaPolicy.resource_type == resource_type,
            QuotaPolicy.period == period,
            QuotaPolicy.model_route_id == model_route_id,
            QuotaPolicy.deleted_at.is_(None),
            QuotaPolicy.enabled.is_(True),
        )
        if exclude_policy_id is not None:
            stmt = stmt.where(QuotaPolicy.id != exclude_policy_id)
        children = (await session.exec(stmt)).all()
        max_child = max((c.limit_value for c in children), default=0)
        if max_child > limit_value:
            raise ConflictException(
                message=(
                    f"Cannot lower organization quota to {limit_value}: "
                    f"active child policy requires {max_child}"
                )
            )
        return

    if owner_principal_id is None:
        return

    parent_stmt = select(QuotaPolicy).where(
        QuotaPolicy.scope_type == QuotaScopeEnum.ORGANIZATION.value,
        QuotaPolicy.scope_id == owner_principal_id,
        QuotaPolicy.resource_type == resource_type,
        QuotaPolicy.period == period,
        QuotaPolicy.model_route_id == model_route_id,
        QuotaPolicy.deleted_at.is_(None),
        QuotaPolicy.enabled.is_(True),
    )
    parent = (await session.exec(parent_stmt)).first()
    if parent is not None and limit_value > parent.limit_value:
        raise ConflictException(
            message=(
                f"Child quota {limit_value} exceeds parent organization "
                f"quota {parent.limit_value}"
            )
        )


async def _get_or_create_counter(
    session: AsyncSession, policy_id: int, period_key: str
) -> QuotaUsageCounter:
    stmt = select(QuotaUsageCounter).where(
        QuotaUsageCounter.policy_id == policy_id,
        QuotaUsageCounter.period_key == period_key,
        QuotaUsageCounter.deleted_at.is_(None),
    )
    counter = (await session.exec(stmt)).first()
    if counter is not None:
        return counter
    counter = QuotaUsageCounter(
        policy_id=policy_id,
        period_key=period_key,
        used_value=0,
        reserved_value=0,
        last_alert_pct=0,
    )
    session.add(counter)
    await session.flush()
    return counter


async def _maybe_emit_quota_alert(
    session: AsyncSession,
    policy: QuotaPolicy,
    counter: QuotaUsageCounter,
) -> None:
    pct = compute_utilization(
        policy.limit_value, counter.used_value, counter.reserved_value
    )
    target_pct = 0
    severity = "warning"
    if pct >= 100.0:
        target_pct = 100
        severity = "critical"
    elif pct >= policy.critical_threshold_pct:
        target_pct = policy.critical_threshold_pct
        severity = "critical"
    elif pct >= policy.warn_threshold_pct:
        target_pct = policy.warn_threshold_pct
        severity = "warning"
    if target_pct <= counter.last_alert_pct:
        return
    counter.last_alert_pct = target_pct
    session.add(counter)
    try:
        from tokenflash.server.alert_engine import trigger_alert

        await trigger_alert(
            session,
            rule_type="quota_threshold",
            dedup_key=(f"quota:{policy.id}:{counter.period_key}:{target_pct}"),
            severity=severity,
            title=f"Quota threshold {target_pct}% reached ({policy.resource_type})",
            message=(
                f"Scope {policy.scope_type}:{policy.scope_id} reached "
                f"{pct:.1f}% of {policy.limit_value} ({policy.period})."
            ),
            owner_principal_id=policy.owner_principal_id,
            payload={
                "policy_id": policy.id,
                "scope_type": policy.scope_type,
                "scope_id": policy.scope_id,
                "resource_type": policy.resource_type,
                "period": policy.period,
                "period_key": counter.period_key,
                "used_value": counter.used_value,
                "reserved_value": counter.reserved_value,
                "limit_value": policy.limit_value,
                "utilization_pct": pct,
            },
        )
    except Exception:
        logger.debug("Failed to emit quota threshold alert", exc_info=True)


async def reserve_quota(
    session: AsyncSession,
    policy: QuotaPolicy,
    *,
    attempt_id: str,
    amount: int,
    resource_ref: Optional[str] = None,
    ttl_seconds: Optional[int] = _DEFAULT_RESERVATION_TTL_SECONDS,
    now: Optional[datetime] = None,
) -> QuotaCheckDecision:
    """Atomically reserve quota units for an in-flight operation.

    Idempotent by ``(policy_id, attempt_id)``.
    """
    if amount <= 0:
        return QuotaCheckDecision(allowed=True, policy_id=policy.id)
    ts = now or _utc_now()
    pkey = current_period_key(policy.period, ts)
    existing = (
        await session.exec(
            select(QuotaReservation).where(
                QuotaReservation.policy_id == policy.id,
                QuotaReservation.attempt_id == attempt_id,
                QuotaReservation.deleted_at.is_(None),
            )
        )
    ).first()
    counter = await _get_or_create_counter(session, policy.id, pkey)
    reset_at = period_reset_time(policy.period, ts)
    if existing is not None:
        rem = policy.limit_value - (counter.used_value + counter.reserved_value)
        return QuotaCheckDecision(
            allowed=True,
            policy_id=policy.id,
            remaining=rem,
            limit_value=policy.limit_value,
            period_key=pkey,
            reset_at=reset_at,
            action=policy.action,
            reason="replay",
        )

    projected = counter.used_value + counter.reserved_value + amount
    if projected > policy.limit_value and policy.action == QuotaActionEnum.BLOCK.value:
        rem = policy.limit_value - (counter.used_value + counter.reserved_value)
        return QuotaCheckDecision(
            allowed=False,
            policy_id=policy.id,
            remaining=rem,
            limit_value=policy.limit_value,
            period_key=pkey,
            reset_at=reset_at,
            action=policy.action,
            reason="quota_exceeded",
        )

    expires_at = (
        ts + timedelta(seconds=ttl_seconds) if ttl_seconds is not None else None
    )
    reservation = QuotaReservation(
        policy_id=policy.id,
        period_key=pkey,
        attempt_id=attempt_id,
        reserved_value=amount,
        status=QuotaReservationStatusEnum.RESERVED.value,
        expires_at=expires_at,
        resource_ref=resource_ref,
    )
    counter.reserved_value += amount
    session.add(reservation)
    session.add(counter)
    await session.flush()
    await _maybe_emit_quota_alert(session, policy, counter)
    rem = policy.limit_value - (counter.used_value + counter.reserved_value)
    return QuotaCheckDecision(
        allowed=True,
        policy_id=policy.id,
        remaining=rem,
        limit_value=policy.limit_value,
        period_key=pkey,
        reset_at=reset_at,
        action=policy.action,
    )


async def settle_quota(
    session: AsyncSession,
    policy_id: int,
    attempt_id: str,
    actual_value: int,
) -> Optional[QuotaReservation]:
    """Convert an open reservation into actual consumed usage."""
    res = (
        await session.exec(
            select(QuotaReservation).where(
                QuotaReservation.policy_id == policy_id,
                QuotaReservation.attempt_id == attempt_id,
                QuotaReservation.deleted_at.is_(None),
            )
        )
    ).first()
    if res is None or res.status != QuotaReservationStatusEnum.RESERVED.value:
        return res
    counter = await _get_or_create_counter(session, policy_id, res.period_key)
    counter.reserved_value = max(0, counter.reserved_value - res.reserved_value)
    counter.used_value += max(0, actual_value)
    res.actual_value = max(0, actual_value)
    res.status = QuotaReservationStatusEnum.SETTLED.value
    session.add(counter)
    session.add(res)
    await session.flush()
    policy = await session.get(QuotaPolicy, policy_id)
    if policy is not None:
        await _maybe_emit_quota_alert(session, policy, counter)
    return res


async def release_quota(
    session: AsyncSession,
    policy_id: int,
    attempt_id: str,
) -> Optional[QuotaReservation]:
    """Release an unused reservation without charging used_value."""
    res = (
        await session.exec(
            select(QuotaReservation).where(
                QuotaReservation.policy_id == policy_id,
                QuotaReservation.attempt_id == attempt_id,
                QuotaReservation.deleted_at.is_(None),
            )
        )
    ).first()
    if res is None or res.status != QuotaReservationStatusEnum.RESERVED.value:
        return res
    counter = await _get_or_create_counter(session, policy_id, res.period_key)
    counter.reserved_value = max(0, counter.reserved_value - res.reserved_value)
    res.actual_value = 0
    res.status = QuotaReservationStatusEnum.RELEASED.value
    session.add(counter)
    session.add(res)
    await session.flush()
    return res


async def reconcile_expired_reservations(
    session: AsyncSession, now: Optional[datetime] = None
) -> int:
    """Release reservations whose TTL has passed without settlement."""
    ts = now or _utc_now()
    rows = (
        await session.exec(
            select(QuotaReservation).where(
                QuotaReservation.status == QuotaReservationStatusEnum.RESERVED.value,
                QuotaReservation.expires_at.is_not(None),
                QuotaReservation.expires_at < ts,
                QuotaReservation.deleted_at.is_(None),
            )
        )
    ).all()
    count = 0
    for res in rows:
        counter = await _get_or_create_counter(session, res.policy_id, res.period_key)
        counter.reserved_value = max(0, counter.reserved_value - res.reserved_value)
        res.status = QuotaReservationStatusEnum.EXPIRED.value
        res.actual_value = 0
        session.add(counter)
        session.add(res)
        count += 1
    if count:
        await session.flush()
    return count


def _matching_scopes(
    *,
    org_id: Optional[int],
    user_id: Optional[int],
    api_key_id: Optional[int],
    model_route_id: Optional[int],
) -> List[Tuple[str, int]]:
    scopes: List[Tuple[str, int]] = []
    if org_id is not None:
        scopes.append((QuotaScopeEnum.ORGANIZATION.value, org_id))
    if user_id is not None:
        scopes.append((QuotaScopeEnum.USER.value, user_id))
    if api_key_id is not None:
        scopes.append((QuotaScopeEnum.API_KEY.value, api_key_id))
    if model_route_id is not None:
        scopes.append((QuotaScopeEnum.MODEL_ROUTE.value, model_route_id))
    return scopes


def _route_matches(entry_route_id: int, request_route_id: Optional[int]) -> bool:
    return entry_route_id == 0 or (
        request_route_id is not None and entry_route_id == request_route_id
    )


def check_token_quota_sync(
    *,
    org_id: Optional[int] = None,
    user_id: Optional[int] = None,
    api_key_id: Optional[int] = None,
    model_route_id: Optional[int] = None,
    estimated_tokens: int = 0,
) -> QuotaCheckDecision:
    """Zero-DB-query hot-path check against cached quota snapshot."""
    snap = get_cached_quota_snapshot_sync()
    if snap is None or not snap.has_active_policies:
        return QuotaCheckDecision(allowed=True)
    scopes = set(
        _matching_scopes(
            org_id=org_id,
            user_id=user_id,
            api_key_id=api_key_id,
            model_route_id=model_route_id,
        )
    )
    if not scopes:
        return QuotaCheckDecision(allowed=True)
    now = _utc_now()
    tightest_remaining: Optional[int] = None
    tightest_decision = QuotaCheckDecision(allowed=True)
    for entry in snap.entries:
        if entry.resource_type != QuotaResourceEnum.TOKENS.value:
            continue
        if not policy_applies_to_owner(
            entry.owner_principal_id, org_id, entry.scope_type
        ):
            continue
        if (entry.scope_type, entry.scope_id) not in scopes:
            continue
        if not _route_matches(entry.model_route_id, model_route_id):
            continue
        remaining = entry.limit_value - (entry.used_value + entry.reserved_value)
        reset_at = period_reset_time(entry.period, now)
        if (
            entry.action == QuotaActionEnum.BLOCK.value
            and remaining - max(0, estimated_tokens) < 0
        ):
            return QuotaCheckDecision(
                allowed=False,
                policy_id=entry.policy_id,
                remaining=remaining,
                limit_value=entry.limit_value,
                period_key=entry.period_key,
                reset_at=reset_at,
                action=entry.action,
                reason="quota_exceeded",
            )
        if tightest_remaining is None or remaining < tightest_remaining:
            tightest_remaining = remaining
            tightest_decision = QuotaCheckDecision(
                allowed=True,
                policy_id=entry.policy_id,
                remaining=remaining,
                limit_value=entry.limit_value,
                period_key=entry.period_key,
                reset_at=reset_at,
                action=entry.action,
            )
    return tightest_decision


async def check_gpu_quota(
    session: AsyncSession,
    *,
    org_id: Optional[int],
    resource_type: str,
    requested_units: int,
    current_used_units: int,
) -> QuotaCheckDecision:
    """Check concurrent GPU count/memory/instance quotas for an organization."""
    if org_id is None or requested_units <= 0:
        return QuotaCheckDecision(allowed=True)
    stmt = select(QuotaPolicy).where(
        QuotaPolicy.scope_type == QuotaScopeEnum.ORGANIZATION.value,
        QuotaPolicy.scope_id == org_id,
        QuotaPolicy.resource_type == resource_type,
        QuotaPolicy.deleted_at.is_(None),
        QuotaPolicy.enabled.is_(True),
    )
    policies = (await session.exec(stmt)).all()
    for policy in policies:
        remaining = policy.limit_value - current_used_units
        if (
            policy.action == QuotaActionEnum.BLOCK.value
            and remaining - requested_units < 0
        ):
            return QuotaCheckDecision(
                allowed=False,
                policy_id=policy.id,
                remaining=remaining,
                limit_value=policy.limit_value,
                period_key=current_period_key(policy.period),
                action=policy.action,
                reason="QuotaExceeded",
            )
    return QuotaCheckDecision(allowed=True)


async def record_token_usage_for_quotas(
    session: AsyncSession,
    *,
    tokens: int,
    org_id: Optional[int] = None,
    user_id: Optional[int] = None,
    api_key_id: Optional[int] = None,
    model_route_id: Optional[int] = None,
    now: Optional[datetime] = None,
) -> int:
    """Increment matching token quota counters from gateway/metrics flush."""
    if tokens <= 0:
        return 0
    scopes = _matching_scopes(
        org_id=org_id,
        user_id=user_id,
        api_key_id=api_key_id,
        model_route_id=model_route_id,
    )
    if not scopes:
        return 0
    ts = now or _utc_now()
    policies = (
        await session.exec(
            select(QuotaPolicy).where(
                QuotaPolicy.resource_type == QuotaResourceEnum.TOKENS.value,
                QuotaPolicy.deleted_at.is_(None),
                QuotaPolicy.enabled.is_(True),
            )
        )
    ).all()
    scope_set = set(scopes)
    updated = 0
    crossed_block = False
    for policy in policies:
        if not policy_applies_to_owner(
            policy.owner_principal_id, org_id, policy.scope_type
        ):
            continue
        if (policy.scope_type, policy.scope_id) not in scope_set:
            continue
        if not _route_matches(policy.model_route_id, model_route_id):
            continue
        pkey = current_period_key(policy.period, ts)
        counter = await _get_or_create_counter(session, policy.id, pkey)
        counter.used_value += tokens
        session.add(counter)
        await _maybe_emit_quota_alert(session, policy, counter)
        if (
            policy.action == QuotaActionEnum.BLOCK.value
            and counter.used_value >= policy.limit_value
        ):
            crossed_block = True
        updated += 1
    if updated:
        await session.flush()
    if crossed_block:
        await broadcast_quota_invalidation()
    return updated


async def reset_policy_counter(
    session: AsyncSession, policy: QuotaPolicy, now: Optional[datetime] = None
) -> QuotaUsageCounter:
    pkey = current_period_key(policy.period, now)
    counter = await _get_or_create_counter(session, policy.id, pkey)
    counter.used_value = 0
    counter.last_alert_pct = 0
    session.add(counter)
    await session.flush()
    await broadcast_quota_invalidation()
    return counter


async def org_instance_counts(
    session: AsyncSession, org_ids: set[int]
) -> Dict[int, int]:
    """Count provisioned GPU instances in one query for all visible policies."""
    from tokenflash.schemas.gpu_instances import GPUInstance, GPUInstancePhase

    if not org_ids:
        return {}
    owner = GPUInstance.owner_principal_id
    # Phase is nested in the JSON status. A not-yet-reconciled instance
    # already reserves a slot, even if its status or phase is null.
    phase = type_coerce(GPUInstance.status, JSON)["phase"].as_string()
    stmt = (
        select(owner, func.count(GPUInstance.id))
        .where(
            owner.in_(org_ids),
            GPUInstance.deleted_at.is_(None),
            func.coalesce(phase, "") != GPUInstancePhase.DELETING.value,
        )
        .group_by(owner)
    )
    return {org: count for org, count in (await session.exec(stmt)).all()}


def _model_allocation(indexes, claim, servers) -> Tuple[int, int]:
    """Use the same committed GPU slots as admission; claims are stored in bytes."""
    slots = len(indexes or [])
    vram = sum((getattr(claim, "vram", None) or {}).values())
    for worker in getattr(servers, "subordinate_workers", None) or []:
        slots += len(getattr(worker, "gpu_indexes", None) or [])
        extra = getattr(worker, "computed_resource_claim", None)
        vram += sum((getattr(extra, "vram", None) or {}).values())
    if getattr(claim, "non_model_workload", False) and not slots:
        return 0, vram
    return max(1, slots), vram


async def org_model_allocations(
    session: AsyncSession, org_ids: set[int]
) -> Dict[int, Tuple[int, int]]:
    """Batch the exact same deployment inventory for status, list and admission.

    Count an unscheduled replica once, never in addition to its instance.
    Only assigned claims contribute to VRAM. Round once per org to MiB.
    """
    from tokenflash.schemas.models import Model, ModelInstance

    if not org_ids:
        return {}
    stmt = (
        select(
            Model.owner_principal_id,
            Model.replicas,
            ModelInstance.id,
            ModelInstance.gpu_indexes,
            ModelInstance.computed_resource_claim,
            ModelInstance.distributed_servers,
        )
        .select_from(Model)
        .outerjoin(
            ModelInstance,
            (ModelInstance.model_id == Model.id) & ModelInstance.deleted_at.is_(None),
        )
        .where(
            Model.owner_principal_id.in_(org_ids),
            Model.deleted_at.is_(None),
        )
    )
    usage: Dict[int, Tuple[int, int]] = {}
    for org, replicas, inst_id, indexes, claim, servers in (
        await session.exec(stmt)
    ).all():
        slots, memory = usage.get(org, (0, 0))
        if inst_id is None:
            extra, size = max(0, int(replicas or 0)), 0
        else:
            extra, size = _model_allocation(indexes, claim, servers)
        usage[org] = (slots + extra, memory + size)
    mib = 1024 * 1024
    return {
        org: (slots, (memory + mib - 1) // mib)
        for org, (slots, memory) in usage.items()
    }


async def count_active_org_gpu_instances(session: AsyncSession, org_id: int) -> int:
    return (await org_instance_counts(session, {org_id})).get(org_id, 0)


async def count_active_org_model_gpus(session: AsyncSession, org_id: int) -> int:
    return (await org_model_allocations(session, {org_id})).get(org_id, (0, 0))[0]


class QuotaReservationReconciler:
    """Leader-only loop expiring stale in-flight quota reservations."""

    def __init__(self, interval_seconds: float = _RECONCILE_INTERVAL_SECONDS):
        self._interval = interval_seconds

    async def run(self) -> None:
        from tokenflash.server.db import async_session

        while True:
            try:
                async with async_session() as session:
                    expired = await reconcile_expired_reservations(session)
                    if expired:
                        await session.commit()
                        logger.info("Expired %d stale quota reservations", expired)
                    await refresh_quota_cache(session)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("QuotaReservationReconciler iteration failed")
            await asyncio.sleep(self._interval)
