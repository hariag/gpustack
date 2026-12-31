"""Expose enabled platform capability flags without leaking secrets or URLs."""

from fastapi import APIRouter, Request
from pydantic import BaseModel

from gpustack.server.cache import is_distributed_cache_enabled

router = APIRouter()


class CapabilitiesPublic(BaseModel):
    multi_tenancy: bool = True
    white_label: bool = True
    ldap: bool = False
    management_audit: bool = False
    ip_access_control: bool = False
    quotas: bool = False
    rate_limits: bool = False
    alerts: bool = False
    billing: bool = False
    resource_topology: bool = False
    ha: bool = False
    gateway_mode: str = "unknown"
    redis_enabled: bool = False
    coordinator: str = "local"


def _gateway_mode(cfg) -> str:
    mode = getattr(cfg, "gateway_mode", None)
    if mode is None:
        return "unknown"
    value = getattr(mode, "value", mode)
    return str(value)


def _coordinator_name(app_state) -> str:
    coordinator = getattr(app_state, "coordinator", None)
    if coordinator is None:
        return "local"
    if not getattr(coordinator, "is_distributed", False):
        return "local"
    return (
        type(coordinator).__name__.replace("Coordinator", "").lower() or "distributed"
    )


@router.get("", response_model=CapabilitiesPublic)
async def get_capabilities(request: Request) -> CapabilitiesPublic:
    """Return enabled module flags and runtime topology mode for the caller."""
    app_state = request.app.state
    cfg = getattr(app_state, "server_config", None) or getattr(
        app_state, "config", None
    )
    coordinator = _coordinator_name(app_state)
    return CapabilitiesPublic(
        multi_tenancy=True,
        white_label=True,
        ldap=False,
        management_audit=False,
        ip_access_control=False,
        quotas=False,
        rate_limits=False,
        alerts=False,
        billing=False,
        resource_topology=False,
        ha=is_distributed_cache_enabled() or coordinator != "local",
        gateway_mode=_gateway_mode(cfg),
        redis_enabled=bool(getattr(cfg, "redis_url", None)),
        coordinator=coordinator,
    )
