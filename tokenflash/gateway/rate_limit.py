"""Higress gateway rate-limit plugin specification builder."""

from typing import Any, Dict, List, Optional

from tokenflash.schemas.rate_limits import RateLimitPolicy


def build_higress_rate_limit_spec(
    policies: List[RateLimitPolicy],
    *,
    redis_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build a Higress ``key-rate-limit`` plugin configuration payload.

    Rules execute after ext-auth and key off the authenticated consumer header
    ``X-Mse-Consumer`` so limits follow caller identity rather than source IP.
    """
    rule_items: List[Dict[str, Any]] = []
    for policy in policies:
        if not policy.enabled or policy.deleted_at is not None:
            continue
        if policy.rpm is None:
            continue
        rule_items.append(
            {
                "key": f"{policy.scope_type}:{policy.scope_id}",
                "limit_by_per_minute": int(policy.rpm),
            }
        )
    spec: Dict[str, Any] = {
        "limit_by_header": "X-Mse-Consumer",
        "limit_keys": rule_items,
        "rejected_code": 429,
        "rejected_msg": "Rate limit exceeded",
    }
    if redis_config:
        spec["redis"] = {
            "service_name": redis_config.get("service_name", ""),
            "service_port": int(redis_config.get("service_port", 6379)),
            "username": redis_config.get("username"),
            "password": redis_config.get("password"),
            "ssl": bool(redis_config.get("ssl", False)),
        }
    return spec
