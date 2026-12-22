"""Opt-in registered workload publisher; stock Worker installs no publisher."""

from __future__ import annotations

from dataclasses import dataclass, replace
from importlib.metadata import version
from types import MappingProxyType

from gpustack.native_prefill.protected_docker import Component, create_verified


@dataclass(frozen=True)
class RegisteredCandidate:
    instance_id: int
    worker_id: int
    restart: int
    workload_name: str
    owner: int
    group: str
    spec: str
    components: tuple[Component, ...]


class RegisteredPublisher:
    """Worker-local exact registration. Currently CPU-only until private network is implemented."""

    def __init__(self, containers, candidates):
        # Only explicit trusted Worker embedding can install this local object.
        self._containers = containers
        table = {c.workload_name: c for c in candidates}
        if len(table) != len(candidates):
            raise ValueError("duplicate protected workload")
        self._candidates = MappingProxyType(table)

    def claims(self, name):
        return name in self._candidates

    def publish(self, manager, latest, item, plan, *, existing):
        worker_id = manager._worker_id
        candidate = self._candidates[plan.name]
        identity = (
            latest.id, worker_id, latest.restart_count or 0, plan.name,
            latest.owner_principal_id, latest.group_id, latest.spec_digest,
        )
        expected = (
            candidate.instance_id, candidate.worker_id, candidate.restart,
            candidate.workload_name, candidate.owner, candidate.group, candidate.spec,
        )
        if (
            identity != expected or latest.worker_id != worker_id
            or item.worker_id != worker_id or item.name != plan.name
            or latest.draining_since is not None or plan.namespace is not None
            or latest.role not in {"prefill", "decode"}
            or not latest.pd_revision_id or existing
        ):
            raise ValueError("protected managed workload did not match fresh registration")
        if any(c.policy.gpu_uuid for c in candidate.components):
            raise ValueError("protected GPU launch requires approved private PD network")
        contract = _require_runtime_contract()
        labels = dict(plan.labels or {})
        work_key, component_key, name_key, index_key = contract
        if set(labels).intersection(contract):
            raise ValueError("reserved runtime labels cannot come from workload plan")
        components = []
        for index, component in enumerate(candidate.components):
            if component.phase == "restart":
                # Runtime's stock sidecar is not accepted by this scoped publisher.
                raise ValueError("protected workload cannot use daemon restart sidecar")
            name = (
                f"{plan.name}-pause" if component.phase == "pause"
                else f"{plan.name}-{component.phase}-{index}"
            )
            options = {**component.create_options, "labels": {
                **labels, work_key: plan.name, component_key: component.phase,
                name_key: component.name, index_key: str(index),
            }}
            components.append(replace(component, name=name, create_options=options))
        if len([c for c in components if c.phase == "pause"]) > 1:
            raise ValueError("at most one protected pause component is supported")

        def assert_current():
            client = manager._clientset.model_instances
            current = client.get(
                id=candidate.instance_id, use_cache=False, check_configuration=True,
            )
            if (
                manager._component_create_invalid(latest, item, current)
                or current.worker_id != candidate.worker_id
                or current.owner_principal_id != candidate.owner
                or current.group_id != candidate.group
                or current.spec_digest != candidate.spec
                or current.pd_revision_id != latest.pd_revision_id
                or current.role != latest.role
                or current.state != "starting"
                or current.pid != latest.pid
            ):
                raise ValueError("protected deployment authority changed")
            execution = client.get_pd_execution_config(id=candidate.instance_id)
            if execution is None or current.role not in execution.plan.roles:
                raise ValueError("protected deployment PD authority is unavailable")

        def init_result(container):
            result = container.wait(timeout=30)
            if result.get("StatusCode") != 0:
                raise ValueError("protected init did not succeed")

        return create_verified(
            self._containers, tuple(components), after_init=init_result,
            before_start=assert_current,
        )


def _require_runtime_contract():
    if version("gpustack-runtime") != "0.2.13.post2":
        raise ValueError("protected Docker labels require reviewed runtime 0.2.13.post2")
    from gpustack_runtime.deployer.docker import (
        _LABEL_COMPONENT,
        _LABEL_COMPONENT_INDEX,
        _LABEL_COMPONENT_NAME,
        _LABEL_WORKLOAD,
    )
    return _LABEL_WORKLOAD, _LABEL_COMPONENT, _LABEL_COMPONENT_NAME, _LABEL_COMPONENT_INDEX
