"""Owned, deployment-scoped internal Docker bridge. No publication or host mode."""

from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import uuid4


_ID = re.compile(r"[0-9a-f]{64}")
_LABEL = "gpustack.ai/protected-network-owner"


@dataclass(frozen=True)
class NetworkScope:
    principal: int
    model: int
    group: str
    restart: int
    worker: int

    def label(self):
        if (
            min(self.principal, self.model, self.worker) <= 0 or self.restart < 0
            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", self.group)
        ):
            raise ValueError("invalid protected network owner")
        return f"{self.principal}:{self.model}:{self.group}:{self.restart}:{self.worker}"


@dataclass(frozen=True)
class OwnedPrivateNetwork:
    id: str
    name: str
    scope: NetworkScope

    def verify(self, attrs, allowed_ids=()):
        if (
            not _ID.fullmatch(self.id)
            or attrs.get("Id") != self.id
            or attrs.get("Name") != self.name
            or attrs.get("Driver") != "bridge"
            or attrs.get("Scope") != "local"
            or attrs.get("Internal") is not True
            or attrs.get("Ingress") is not False
            or attrs.get("Attachable") is not False
            or attrs.get("EnableIPv6") is not False
            or (attrs.get("Labels") or {}).get(_LABEL) != self.scope.label()
            or not set((attrs.get("Containers") or {}).keys()) <= set(allowed_ids)
        ):
            raise ValueError("protected Docker internal network readback did not match")


    def verify_attachment(self, attrs, *, container_id, expected_role, allowed_roles):
        host = attrs.get("HostConfig") or {}
        net = attrs.get("NetworkSettings") or {}
        endpoints = net.get("Networks") or {}
        labels = (attrs.get("Config") or {}).get("Labels") or {}
        if (
            not _ID.fullmatch(container_id)
            or attrs.get("Id") != container_id
            or expected_role not in allowed_roles
            or labels.get(_LABEL) != self.scope.label()
            or labels.get(_LABEL + "-role") != expected_role
            or host.get("NetworkMode") not in {self.id, self.name}
            or host.get("Privileged") is not False
            or host.get("Runtime") != "runc"
            or host.get("PortBindings")
            or host.get("PublishAllPorts")
            or set(endpoints) != {self.name}
            or endpoints[self.name].get("NetworkID") != self.id
            or not endpoints[self.name].get("EndpointID")
            or any(net_port is not None for net_port in (net.get("Ports") or {}).values())
        ):
            raise ValueError("container was not exclusively attached to its approved private network")


def open_network(collection, scope):
    """Use a caller-owned daemon/network namespace; never borrow by name."""
    name = "gpustack-protected-" + uuid4().hex
    labels = {_LABEL: scope.label()}
    resource = collection.create(
        name, driver="bridge", internal=True, attachable=False,
        enable_ipv6=False, labels=labels,
    )
    owned = OwnedPrivateNetwork(resource.id, name, scope)
    try:
        resource.reload()
        owned.verify(resource.attrs)
    except BaseException:
        # Only remove the actual object returned by this create. Do not touch
        # a same-name or nonempty network if inspection cannot establish ownership.
        if (
            resource.id == owned.id and _ID.fullmatch(owned.id)
            and resource.attrs.get("Id") == owned.id
            and resource.attrs.get("Name") == owned.name
            and (resource.attrs.get("Labels") or {}).get(_LABEL) == scope.label()
            and not resource.attrs.get("Containers")
        ):
            resource.remove()
        raise
    return owned


def close_network(collection, owned):
    resource = collection.get(owned.id)
    resource.reload()
    owned.verify(resource.attrs)
    resource.remove()
