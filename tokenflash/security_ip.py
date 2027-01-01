"""Unified three-tier inbound IP access control evaluator and cache."""

from dataclasses import dataclass
import ipaddress
import time
from typing import Dict, List, Optional, Tuple, Union

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.schemas.ip_access_rules import (
    IPAccessRule,
    IPRuleScopeEnum,
    IPRuleTypeEnum,
)
from tokenflash.server.cache import (
    delete_cache_by_key,
    register_cache_clear_hook,
    register_key_invalidation_hook,
)
from tokenflash.server.settings.ip_access import (
    IP_ACCESS_CONTROL,
    IPAccessControlConfig,
)
from tokenflash.server.settings.reader import read_online_typed

IPNetwork = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
IPAddress = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

IP_RULES_CACHE_KEY = "ip_rules"
_IP_RULES_CACHE_TTL_SECONDS = 60.0


@dataclass(frozen=True)
class CompiledIPRule:
    id: Optional[int]
    scope_type: str
    scope_id: Optional[int]
    rule_type: str
    network: IPNetwork
    priority: int


@dataclass(frozen=True)
class IPRulesSnapshot:
    config: IPAccessControlConfig
    bypass_networks: Tuple[IPNetwork, ...]
    by_scope: Dict[Tuple[str, Optional[int]], Tuple[CompiledIPRule, ...]]

    @property
    def has_active_rules(self) -> bool:
        return self.config.enabled or bool(self.by_scope)


@dataclass(frozen=True)
class IPDecision:
    allowed: bool
    matched_rule_id: Optional[int] = None
    matched_scope: Optional[str] = None
    reason: str = "allowed"


_ip_cache: Optional[Tuple[float, IPRulesSnapshot]] = None


def invalidate_ip_rules_cache() -> None:
    global _ip_cache
    _ip_cache = None


register_cache_clear_hook(invalidate_ip_rules_cache)
register_key_invalidation_hook(IP_RULES_CACHE_KEY, invalidate_ip_rules_cache)


async def broadcast_ip_rules_invalidation() -> None:
    invalidate_ip_rules_cache()
    await delete_cache_by_key(_key=IP_RULES_CACHE_KEY)


def get_cached_ip_snapshot_sync() -> Optional[IPRulesSnapshot]:
    if _ip_cache is None:
        return None
    expires_at, snapshot = _ip_cache
    if time.monotonic() >= expires_at:
        return None
    return snapshot


def build_snapshot(
    config: IPAccessControlConfig, rules: List[IPAccessRule]
) -> IPRulesSnapshot:
    grouped: Dict[Tuple[str, Optional[int]], List[CompiledIPRule]] = {}
    for row in rules:
        if not row.enabled or row.deleted_at is not None:
            continue
        network = ipaddress.ip_network(row.cidr, strict=False)
        scope_id = (
            None if row.scope_type == IPRuleScopeEnum.PLATFORM.value else row.scope_id
        )
        key = (row.scope_type, scope_id)
        grouped.setdefault(key, []).append(
            CompiledIPRule(
                id=row.id,
                scope_type=row.scope_type,
                scope_id=scope_id,
                rule_type=row.rule_type,
                network=network,
                priority=row.priority,
            )
        )
    frozen = {
        key: tuple(sorted(items, key=lambda r: (r.priority, r.id or 0)))
        for key, items in grouped.items()
    }
    bypass = tuple(
        ipaddress.ip_network(cidr, strict=False) for cidr in config.lockout_bypass_cidrs
    )
    return IPRulesSnapshot(config=config, bypass_networks=bypass, by_scope=frozen)


async def load_ip_rules_snapshot(
    session: AsyncSession, cfg, *, use_cache: bool = True
) -> IPRulesSnapshot:
    global _ip_cache
    if use_cache:
        cached = get_cached_ip_snapshot_sync()
        if cached is not None:
            return cached
    online = await read_online_typed(session, cfg, IP_ACCESS_CONTROL)
    config = online.value if online is not None else IPAccessControlConfig()
    rows = (
        await session.exec(
            select(IPAccessRule).where(
                IPAccessRule.enabled.is_(True),
                IPAccessRule.deleted_at.is_(None),
            )
        )
    ).all()
    snapshot = build_snapshot(config, list(rows))
    _ip_cache = (time.monotonic() + _IP_RULES_CACHE_TTL_SECONDS, snapshot)
    return snapshot


def _parse_ip(raw_ip: str) -> Optional[IPAddress]:
    if not raw_ip:
        return None
    try:
        return ipaddress.ip_address(raw_ip.strip())
    except ValueError:
        return None


def _evaluate_scope(
    ip_obj: IPAddress, rules: Tuple[CompiledIPRule, ...], scope_name: str
) -> Optional[IPDecision]:
    has_allow = False
    matched_allow: Optional[CompiledIPRule] = None
    for rule in rules:
        if rule.rule_type == IPRuleTypeEnum.DENY.value:
            if ip_obj in rule.network:
                return IPDecision(
                    allowed=False,
                    matched_rule_id=rule.id,
                    matched_scope=scope_name,
                    reason=f"{scope_name}_deny",
                )
        elif rule.rule_type == IPRuleTypeEnum.ALLOW.value:
            has_allow = True
            if matched_allow is None and ip_obj in rule.network:
                matched_allow = rule
    if has_allow and matched_allow is None:
        return IPDecision(
            allowed=False,
            matched_rule_id=None,
            matched_scope=scope_name,
            reason=f"{scope_name}_allowlist_miss",
        )
    if matched_allow is not None:
        return IPDecision(
            allowed=True,
            matched_rule_id=matched_allow.id,
            matched_scope=scope_name,
            reason=f"{scope_name}_allow",
        )
    return None


def evaluate_ip_access(
    client_ip: str,
    snapshot: IPRulesSnapshot,
    *,
    org_id: Optional[int] = None,
    api_key_id: Optional[int] = None,
    route_id: Optional[int] = None,
    check_platform_only: bool = False,
) -> IPDecision:
    """Evaluate inbound IP access across platform, org, key, and route scopes."""
    if not snapshot.has_active_rules:
        return IPDecision(allowed=True, reason="disabled")
    ip_obj = _parse_ip(client_ip)
    if ip_obj is None:
        if snapshot.config.enabled and snapshot.config.default_action == "deny":
            return IPDecision(
                allowed=False, matched_scope="platform", reason="invalid_ip"
            )
        return IPDecision(allowed=True, reason="unknown_ip")

    if any(ip_obj in net for net in snapshot.bypass_networks):
        return IPDecision(
            allowed=True, matched_scope="platform", reason="lockout_bypass"
        )

    scopes: List[Tuple[str, Optional[int]]] = [(IPRuleScopeEnum.PLATFORM.value, None)]
    if not check_platform_only:
        if org_id is not None:
            scopes.append((IPRuleScopeEnum.ORGANIZATION.value, org_id))
        if api_key_id is not None:
            scopes.append((IPRuleScopeEnum.API_KEY.value, api_key_id))
        if route_id is not None:
            scopes.append((IPRuleScopeEnum.MODEL_ROUTE.value, route_id))

    last_allow: Optional[IPDecision] = None
    platform_matched_allow = False
    for scope_type, scope_id in scopes:
        rules = snapshot.by_scope.get((scope_type, scope_id))
        if not rules:
            continue
        decision = _evaluate_scope(ip_obj, rules, scope_type)
        if decision is None:
            continue
        if not decision.allowed:
            return decision
        if scope_type == IPRuleScopeEnum.PLATFORM.value:
            platform_matched_allow = True
        last_allow = decision

    if (
        snapshot.config.enabled
        and snapshot.config.default_action == "deny"
        and not platform_matched_allow
    ):
        return IPDecision(
            allowed=False,
            matched_scope="platform",
            reason="platform_default_deny",
        )
    return last_allow or IPDecision(allowed=True, reason="default_allow")


def check_platform_lockout(
    caller_ip: str, config: IPAccessControlConfig, rules: List[IPAccessRule]
) -> Optional[IPDecision]:
    """Return the blocking decision if the candidate platform rules lock out caller."""
    snapshot = build_snapshot(config, rules)
    decision = evaluate_ip_access(caller_ip, snapshot, check_platform_only=True)
    return decision if not decision.allowed else None
