"""Worker-owned managed group bridge; policy, runtime and retirement share one owner."""

from dataclasses import dataclass
import ipaddress
import re
from threading import RLock
from uuid import uuid4

from gpustack.native_prefill.operator_network_gate import OperatorNetworkGate
from gpustack.native_prefill.operator_worker_authority import OperatorLaunch
from gpustack.native_prefill.private_network import NetworkScope, close_network, open_network
from gpustack.native_prefill.protected_docker import create_verified


@dataclass(frozen=True)
class GroupIdentity:
    principal: int
    cluster: int
    model: int
    group: str
    revision: int
    spec: str
    worker: int

    @classmethod
    def from_launch(cls, launch):
        return cls(launch.scope.principal_id, launch.scope.cluster_id, launch.model_id,
                   launch.group_id, launch.revision_id, launch.spec_digest, launch.actor.worker_id)


class ManagedOperatorGroup:
    """An explicitly allocated, non-reusable cohort on one Worker-local daemon."""

    def __init__(self, identity, network_collection, container_collection, image_collection):
        if not isinstance(identity, GroupIdentity):
            raise ValueError("protected group needs canonical committed identity")
        self.identity = identity
        self._networks = network_collection
        self._containers = container_collection
        self._images = image_collection
        self._mutex = RLock()
        self._nonce = uuid4().hex
        self._network = None
        self._retired = False
        self._failed = False
        self._members: dict = {}

    def _ensure(self):
        if self._network is None:
            self._network = open_network(self._networks, NetworkScope(
                principal=self.identity.principal, worker=self.identity.worker,
                model=self.identity.model,
                group=self._nonce, restart=self.identity.revision,
            ))
        return self._network

    def _check_image(self, launch):
        fact = launch.facts
        local = self._images.get(fact.immutable_image)
        attrs = local.attrs
        if (
            local.id != fact.config_digest or attrs.get("Id") != fact.config_digest
            or fact.immutable_image not in (attrs.get("RepoDigests") or ())
            or f'{attrs.get("Os")}/{attrs.get("Architecture")}' != fact.platform
        ):
            raise ValueError("protected runtime image does not match its immutable artifact")

    def publish(self, *, launch, local_item, components, authority, runtime_labels,
                after_init):
        with self._mutex:
            if (
                self._retired or self._failed or not isinstance(launch, OperatorLaunch)
                or GroupIdentity.from_launch(launch) != self.identity
                or local_item.name in self._members
                or any(existing[4] == launch.uuid for existing in self._members.values())
                or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,180}", local_item.name)
            ):
                raise ValueError("protected workload is not a fresh member of this group")
            authority.require_workload(launch, local_item)
            run = [component for component in components if component.phase == "run"]
            if (
                len(run) != 1 or run[0].policy.gpu_uuid != launch.uuid
                or run[0].policy.image_id != launch.facts.config_digest
                or any(c.policy.gpu_uuid for c in components if c.phase != "run")
                or not runtime_labels or any(
                    (c.create_options.get("labels") or {}).get(k) != v
                    for c in components for k, v in runtime_labels.items()
                )
            ):
                raise ValueError("operator role does not match its single GPU/image/runtime owner")
            self._check_image(launch)
            prior = []
            network = self._ensure()
            for _, role, _, containers, _ in self._members.values():
                for cid in containers:
                    obj = self._containers.get(cid)
                    obj.reload()
                    network.verify_attachment(
                        obj.attrs, container_id=cid, expected_role=role,
                        allowed_roles={"prefill", "decode", "router"},
                    )
                    prior.append(cid)
            gate = OperatorNetworkGate(
                network, self._networks, {run[0].name: launch.role},
                prior_verified_ids=prior,
            )
            approved = tuple(gate.attach(c) if c is run[0] else c for c in components)
            def before_start():
                authority.require_workload(launch, local_item)
                self._check_image(launch)

            try:
                owned = create_verified(
                    self._containers, approved, network_gate=gate,
                    before_start=before_start,
                    after_init=after_init,
                )
            except BaseException:
                # No following member can reuse a partially rolled back group.
                # Existing healthy siblings remain owned by normal retirement.
                self._failed = True
                if not self._members:
                    self._close()
                raise
            active = tuple(c.id for spec, c in zip(
                sorted(approved, key=lambda entry: ("pause", "init", "run", "restart").index(entry.phase)),
                owned, strict=True,
            ) if spec.phase == "run")
            self._members[local_item.name] = (
                (launch.actor.instance_id, launch.actor.restart_count), launch.role,
                tuple(c.id for c in owned), active, launch.uuid,
            )
            return owned

    def private_host(self, launch, name):
        """Resolve an exact live protected role, not an address from the request."""
        with self._mutex:
            entry = self._members.get(name)
            if (
                self._retired or self._failed or not self._network or not entry
                or entry[0] != (launch.actor.instance_id, launch.actor.restart_count)
                or entry[1] != launch.role or entry[4] != launch.uuid
                or GroupIdentity.from_launch(launch) != self.identity
            ):
                raise ValueError("protected network has no current owned member")
            network = self._networks.get(self._network.id)
            network.reload()
            allowed = {cid for member in self._members.values() for cid in member[3]}
            self._network.verify(network.attrs, allowed)
            cid, = entry[3]
            container = self._containers.get(cid)
            container.reload()
            attrs = container.attrs
            self._network.verify_attachment(
                attrs, container_id=cid, expected_role=launch.role,
                allowed_roles={"prefill", "decode", "router"},
            )
            if (
                (attrs.get("State") or {}).get("Running") is not True
                or attrs.get("Image") != launch.facts.config_digest
            ):
                raise ValueError("protected endpoint is not the running approved model")
            endpoint = attrs["NetworkSettings"]["Networks"][self._network.name]
            ips = ipaddress.ip_address(endpoint["IPAddress"])
            bridge = (network.attrs.get("IPAM") or {}).get("Config") or ()
            candidates = [
                (ipaddress.ip_network(spec["Subnet"]), ipaddress.ip_address(spec["Gateway"]))
                for spec in bridge if spec.get("Subnet") and spec.get("Gateway")
            ]
            peers = (network.attrs.get("Containers") or {}).get(cid, {})
            if (
                not isinstance(ips, ipaddress.IPv4Address) or not ips.is_private
                or ips.is_loopback or ips.is_link_local
                or not any(ips in net and ips != gateway for net, gateway in candidates)
                or peers.get("EndpointID") != endpoint.get("EndpointID")
                or ipaddress.ip_interface(peers.get("IPv4Address", "")).ip != ips
            ):
                raise ValueError("protected endpoint does not match its internal bridge IPAM")
            return str(ips)

    def confirm_member_retired(self, *, name, instance_id, restart_count):
        """Use only after the ordinary Worker runtime stop readback is empty."""
        with self._mutex:
            entry = self._members.get(name)
            if entry is None:
                return
            if entry[0] != (instance_id, restart_count):
                raise ValueError("retirement does not match the protected Worker generation")
            for cid in entry[2]:
                try:
                    self._containers.get(cid).reload()
                except Exception as error:
                    if getattr(error, "status_code", None) != 404:
                        raise
                else:
                    raise ValueError("registered protected runtime object still exists")
            if len(self._members) == 1:
                # If bridge retirement itself fails, keep this exact last
                # member in the registry so the same safe retirement can retry.
                self._retired = True
                self._close()
            self._members.pop(name)

    def _close(self):
        if self._network is not None:
            close_network(self._networks, self._network)
            self._network = None


class OperatorRegisteredDispatcher:
    """A single Worker-local ServeManager adapter, never auto-configured.

    The trusted owner records only material produced from approved local
    runtime plan construction; the normal Worker invokes publication after
    the Server has stored the exact workload manifest. No API populates this.
    """

    def __init__(self, authority, *, approved_runtime):
        self._authority = authority
        self._runtime = approved_runtime
        self._lock = RLock()
        self._registered = {}

    def register(self, group, *, launch, workload_name, components):
        if not isinstance(group, ManagedOperatorGroup) or not isinstance(launch, OperatorLaunch):
            raise ValueError("operator registration must come from its trusted Worker owner")
        self._authority.revalidate(launch)
        if group.identity != GroupIdentity.from_launch(launch):
            raise ValueError("operator workload identity is not part of its committed group")
        with self._lock:
            if workload_name in self._registered:
                raise ValueError("operator workload is already registered")
            self._registered[workload_name] = (group, launch, tuple(components))

    def claims(self, name):
        with self._lock:
            return name in self._registered

    def publish(self, manager, latest, item, plan, *, existing):
        if existing or plan.name != item.name or plan.namespace is not None:
            raise ValueError("operator scope cannot adopt an existing runtime workload")
        with self._lock:
            group, launch, components = self._registered[plan.name]
        if latest.id != launch.actor.instance_id or manager._worker_id != launch.actor.worker_id:
            raise ValueError("operator workload Worker changed during launch")
        # The builder binds protected SDK labels to the standard registered
        # plan. Runtime ownership labels are verified again on Docker readback.
        runtime_labels, components, after_init = self._runtime.bind_registered_plan(
            manager, latest, item, plan, launch=launch, components=components,
        )
        return group.publish(
            launch=launch, local_item=item, components=tuple(components),
            authority=self._authority, runtime_labels=runtime_labels, after_init=after_init,
        )

    def private_host(self, current, *, name, port, dp_rank):
        """Verify the same native authority, workload endpoint, and local bridge."""
        with self._lock:
            entry = self._registered.get(name)
        if not entry or dp_rank != 0:
            raise ValueError("protected route has no registered local rank")
        group, launch, _ = entry
        manifest = current.distributed_servers
        candidates = [
            item for item in (manifest.workloads or ()) if item.name == name
            and item.worker_id == launch.actor.worker_id
            and item.state == "running" and len(item.dp_rank_placements) == 1
            and item.dp_rank_placements[0].node_rank == 0
            and item.dp_rank_placements[0].dp_rank == 0
            and item.dp_rank_placements[0].api_port == port
        ] if manifest else []
        if (
            len(candidates) != 1 or current.owner_principal_id != launch.scope.principal_id
            or current.worker_id != launch.actor.worker_id or current.role != launch.role
            or current.pid != launch.actor.pid or (current.restart_count or 0) != launch.actor.restart_count
            or current.id != launch.actor.instance_id or current.model_id != launch.model_id
            or current.pd_revision_id != launch.revision_id or current.spec_digest != launch.spec_digest
            or current.group_id != launch.group_id or current.draining_since is not None
        ):
            raise ValueError("protected readiness destination does not match active Worker rank")
        self._authority.revalidate(launch, for_readiness=True)
        return group.private_host(launch, name)

    def confirm_retired(self, mi):
        with self._lock:
            targets = tuple(
                (name, group, launch) for name, (group, launch, _) in self._registered.items()
                if launch.actor.instance_id == mi.id
                and launch.actor.restart_count == (mi.restart_count or 0)
            )
            for name, group, launch in targets:
                group.confirm_member_retired(
                    name=name, instance_id=launch.actor.instance_id,
                    restart_count=launch.actor.restart_count,
                )
                self._registered.pop(name)


class OperatorDockerRuntime:
    """Only add version-pinned native ownership labels to a vetted plan."""

    def bind_registered_plan(self, manager, latest, item, plan, *, launch, components):
        from dataclasses import replace
        from importlib.metadata import version

        if version("gpustack-runtime") != "0.2.13.post2":
            raise ValueError("protected Docker requires a reviewed runtime protocol")
        from gpustack_runtime.deployer.docker import (
            _LABEL_COMPONENT,
            _LABEL_COMPONENT_INDEX,
            _LABEL_COMPONENT_NAME,
            _LABEL_WORKLOAD,
        )

        own = manager._registered_workload_labels(latest, item)
        keys = {_LABEL_COMPONENT, _LABEL_COMPONENT_INDEX, _LABEL_COMPONENT_NAME, _LABEL_WORKLOAD}
        labels = plan.labels or {}
        if (
            not own or any(labels.get(k) != v for k, v in own.items())
            or keys.intersection(labels) or plan.name != item.name
            or item.worker_id != launch.actor.worker_id
        ):
            raise ValueError("protected Docker runtime registration labels do not match")

        vetted = []
        if len({component.name for component in components}) != len(components):
            raise ValueError("protected plan component identity is not unique")
        for i, component in enumerate(components):
            if component.phase not in {"pause", "init", "run"}:
                raise ValueError("protected role forbids unmanaged Docker restart")
            original = component.create_options.get("labels") or {}
            if keys.intersection(original) or any(k in original and original[k] != v for k,v in own.items()):
                raise ValueError("protected runtime ownership label cannot be supplied by role")
            name = f"{plan.name}-{component.phase}-{i}"
            options = component.create_options
            environment = dict(options.get("environment") or {})
            if "VLLM_NIXL_SIDE_CHANNEL_PORT" in environment:
                if len(name) > 63 or "VLLM_NIXL_SIDE_CHANNEL_HOST" in environment:
                    raise ValueError("protected vLLM peer needs its own private DNS identity")
                environment["VLLM_NIXL_SIDE_CHANNEL_HOST"] = name
                options = {**options, "environment": environment}
            vetted.append(replace(component, name=name, create_options={
                **options, "labels": {
                    **original, **own, _LABEL_WORKLOAD: plan.name,
                    _LABEL_COMPONENT: component.phase, _LABEL_COMPONENT_NAME: component.name,
                    _LABEL_COMPONENT_INDEX: str(i),
                },
            }))

        def init_result(object):
            if object.wait(timeout=30).get("StatusCode") != 0:
                raise ValueError("protected init did not succeed")

        return own, tuple(vetted), init_result
