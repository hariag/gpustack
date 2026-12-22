"""One Worker-owned bridge reservation; no new route or host network mode."""

from dataclasses import replace

from gpustack.native_prefill.private_network import OwnedPrivateNetwork, _LABEL


class OperatorNetworkGate:
    """Bind named roles to this exact already-created owned bridge.

    The caller owns this per-deployment object and must keep ports internal.
    No API-provided names, container IDs, network ID or aliases are accepted
    by a standard Worker endpoint.
    """

    def __init__(
        self, network: OwnedPrivateNetwork, collection, roles, *, prior_verified_ids=()
    ):
        if not isinstance(network, OwnedPrivateNetwork):
            raise ValueError("missing Worker-owned bridge")
        roles = dict(roles)
        if (
            not roles
            or not set(roles.values()) <= {"prefill", "decode", "router"}
        ):
            raise ValueError("unsupported bridge member map")
        self._network = network
        self._collection = collection
        self._roles = roles
        self._prior_verified_ids = frozenset(prior_verified_ids)

    def attach(self, component):
        role = self._roles.get(component.name)
        if role is None or component.phase != "run" or component.policy.network_mode != "none":
            raise ValueError("only approved run roles can attach to the protected bridge")
        if any(key in component.create_options for key in (
            "network", "networking_config", "ports", "publish_all_ports",
            "hostname", "links", "extra_hosts", "aliases",
        )):
            raise ValueError("unsupported preconfigured network on protected workload")
        labels = dict(component.create_options.get("labels", {}))
        if _LABEL in labels or _LABEL + "-role" in labels:
            raise ValueError("network role labels are owned by the protected Worker")
        labels.update({_LABEL: self._network.scope.label(), _LABEL + "-role": role})
        return replace(
            component,
            policy=replace(component.policy, network_mode=self._network.name),
            create_options={
                **component.create_options, "network_mode": self._network.name, "labels": labels,
            },
        )

    def _allowed(self, owned):
        return self._prior_verified_ids | {cid for component, _, cid in owned if component.name in self._roles}

    def _check_network(self, owned):
        net = self._collection.get(self._network.id)
        net.reload()
        self._network.verify(net.attrs, self._allowed(owned))

    def verify_created(self, component, attrs, cid, owned):
        self._check_network(owned)
        role = self._roles.get(component.name)
        if role is None:
            if component.policy.network_mode != "none":
                raise ValueError("an unapproved component joined a protected network")
            return
        host = attrs.get("HostConfig") or {}
        networking = attrs.get("NetworkSettings") or {}
        endpoints = networking.get("Networks") or {}
        labels = (attrs.get("Config") or {}).get("Labels") or {}
        # Docker may defer the EndpointID until start. Assert the actual
        # immutable network and refuse any additional attachment beforehand.
        if (
            attrs.get("Id") != cid or component.policy.network_mode != self._network.name
            or host.get("NetworkMode") != self._network.name
            or set(endpoints) - {self._network.name}
            or (endpoints and endpoints[self._network.name].get("NetworkID") not in {
                "", self._network.id,
            })
            or labels.get(_LABEL) != self._network.scope.label()
            or labels.get(_LABEL + "-role") != role
            or host.get("PortBindings") or host.get("PublishAllPorts")
        ):
            raise ValueError("invalid protected private-network plan before start")

    def verify_started(self, component, attrs, cid, owned):
        self._check_network(owned)
        role = self._roles.get(component.name)
        if role is not None:
            self._network.verify_attachment(
                attrs, container_id=cid, expected_role=role, allowed_roles=self._roles.values(),
            )
