"""Translate only actually published native port reservations into role ports."""

from gpustack.schemas.deeplink_local_launch import (
    BW150_NATIVE_PORT_BANDS,
    BW150RolePorts,
)


def native_bw150_reserved_ports(instance) -> BW150RolePorts:
    """Fail closed on stale, partial, aliased, or unnamed reservation layouts."""
    named = instance.named_ports or {}
    if set(named) != set(BW150_NATIVE_PORT_BANDS) or any(
        named[key].count != 1 for key in BW150_NATIVE_PORT_BANDS
    ):
        raise ValueError("native BW150 named reservations are incomplete or ambiguous")
    values = BW150RolePorts(
        api=instance.port,
        nixl=named["kv_side_channel"].base,
        lmcache=named["deeplink_lmcache"].base,
        lmcache_http=named["deeplink_lmcache_http"].base,
    )
    ports = instance.ports or []
    expected = {values.api, values.nixl, values.lmcache, values.lmcache_http}
    if len(ports) != 4 or ports[0] != values.api or set(ports) != expected:
        raise ValueError("native BW150 persisted ports do not match reservations")
    return values
