"""Per-deployment transaction. No daemon singleton or stock deployment hook."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from gpustack.native_prefill.protected_profile import ProtectedProfile


@dataclass(frozen=True)
class Component:
    name: str
    phase: str
    policy: ProtectedProfile
    create_options: dict[str, Any]


class ProtectedLaunchError(RuntimeError):
    pass


def create_verified(
    collection: Any,
    components: tuple[Component, ...],
    *,
    after_init: Callable[[Any], None],
    before_start: Callable[[], None] | None = None,
    network_gate: Any = None,
) -> tuple[Any, ...]:
    """Plan from trusted Worker state only; init is awaited before model starts.

    The collection is a Docker SDK container collection for this deployment.
    Never discover/reuse an existing object by a user-controlled name.
    """
    if any(c.policy.network_mode != "none" for c in components) and network_gate is None:
        raise ProtectedLaunchError("approved protected private network gate is absent")
    phase_order = {"pause": 0, "init": 1, "run": 2, "restart": 3}
    if (
        not components
        or not any(c.phase == "run" for c in components)
        or any(c.phase not in phase_order for c in components)
        or len({c.name for c in components}) != len(components)
    ):
        raise ProtectedLaunchError("invalid protected deployment components")
    ordered = tuple(sorted(components, key=lambda c: phase_order[c.phase]))
    owned: list[tuple[Component, Any, str]] = []
    try:
        for spec in ordered:
            obj = collection.create(
                spec.policy.image_id, name=spec.name, **spec.create_options,
            )
            cid = obj.id
            if not isinstance(cid, str) or not re.fullmatch(r"[0-9a-f]{64}", cid):
                raise ProtectedLaunchError("Docker create returned an invalid identity")
            owned.append((spec, obj, cid))
        # Validate ALL components before the first start, not lazily by phase.
        for spec, obj, cid in owned:
            obj.reload()
            spec.policy.verify_created(obj.attrs, container_id=cid)
            if network_gate is not None:
                network_gate.verify_created(spec, obj.attrs, cid, owned)
            labels = spec.create_options.get("labels")
            if labels is not None and any(
                (obj.attrs.get("Config", {}).get("Labels") or {}).get(k) != v
                for k, v in labels.items()
            ):
                raise ProtectedLaunchError("protected container labels failed readback")
        for spec, obj, cid in owned:
            obj.reload()
            spec.policy.verify_created(obj.attrs, container_id=cid)
            if network_gate is not None:
                network_gate.verify_created(spec, obj.attrs, cid, owned)
            labels = spec.create_options.get("labels")
            if labels is not None and any(
                (obj.attrs.get("Config", {}).get("Labels") or {}).get(k) != v
                for k, v in labels.items()
            ):
                raise ProtectedLaunchError("protected container labels failed readback")
            if before_start is not None:
                before_start()
            obj.start()
            if network_gate is not None:
                obj.reload()
                network_gate.verify_started(spec, obj.attrs, cid, owned)
            if spec.phase == "init":
                after_init(obj)
        return tuple(obj for _, obj, _ in owned)
    except BaseException as error:
        failures = []
        for _, obj, cid in reversed(owned):
            try:
                if obj.id != cid:
                    failures.append(cid)
                    continue
                obj.remove(force=True, v=True)
            except Exception as cleanup_error:
                if getattr(cleanup_error, "status_code", None) != 404:
                    failures.append(cid)
        if failures:
            raise ProtectedLaunchError("protected deployment cleanup incomplete") from error
        raise
