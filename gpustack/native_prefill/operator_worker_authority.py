"""Bind the exact Worker-owned policy to an active, authenticated PD launch."""

from dataclasses import dataclass
from pathlib import Path
import re
from time import time

from gpustack.scheduler.pd_artifact_platform import worker_matches_artifact_platform
from gpustack.schemas.model_revisions import PDExecutionConfig
from gpustack.schemas.models import ModelInstanceLaunchIdentity, ModelInstancePublic
from gpustack.schemas.workers import WorkerPublic
from gpustack.server.pd.operator_catalog import _read_operator_file, parse_operator_policy
from gpustack.server.pd.operator_engine_facts import (
    AuthorizedScope, EngineFacts, worker_claims_approval,
)


@dataclass(frozen=True)
class OperatorLaunch:
    actor: ModelInstanceLaunchIdentity
    scope: AuthorizedScope
    role: str
    model_id: int
    group_id: str
    spec_digest: str
    revision_id: int
    revision: int
    catalog_digest: str
    uuid: str
    facts: EngineFacts


def _actor(instance, *, allow_running=False):
    # Require the actual Worker GET model, not a model request dictionary.
    if not isinstance(instance, ModelInstancePublic):
        raise ValueError("missing authenticated model instance")
    actor = ModelInstanceLaunchIdentity.from_instance(instance)
    managed = instance.distributed_servers
    if (
        actor is None or actor.pid <= 0 or actor.worker_id <= 0
        or instance.state not in ({"starting", "running"} if allow_running else {"starting"})
        or instance.draining_since is not None
        or not isinstance(instance.pd_revision_id, int) or instance.pd_revision_id <= 0
        or not instance.group_id or not instance.spec_digest
        or instance.role not in {"prefill", "decode"}
        or instance.gpu_type != "cuda"
        or (managed and (managed.subordinate_workers or managed.stop_requested))
        or len(instance.gpu_indexes or ()) != 1
    ):
        raise ValueError("operator model placement is no longer active")
    return actor


def _bind(registry, member, worker, execution, now, *, allow_running=False):
    actor = _actor(member, allow_running=allow_running)
    if not isinstance(worker, WorkerPublic) or not isinstance(execution, PDExecutionConfig):
        raise ValueError("missing authenticated Worker execution")
    scope = AuthorizedScope(member.owner_principal_id, member.cluster_id)
    if (worker.me is not True or worker.id != actor.worker_id or worker.cluster_id != scope.cluster_id
        or worker.owner_principal_id != scope.principal_id):
        raise ValueError("operator Worker scope differs from the committed deployment")
    plan = execution.plan
    role = plan.roles.get(member.role)
    artifact = role.artifact if role else None
    if (not artifact or plan.mode != "vllm-nixl" or plan.topology != "pd"
        or plan.vendor != "nvidia" or role.backend != "vLLM"
        or role.image_name != artifact.image_name or execution.revision <= 0
        or not plan.catalog_digest):
        raise ValueError("operator artifact is not part of the launchable PD revision")
    facts = registry.lookup(scope, member.role, artifact.image_name, artifact.platform, now=now)
    if facts is None or (
        artifact.manifest_digest != facts.manifest_digest
        or artifact.operator_config_digest != facts.config_digest
        or artifact.operator_receipt_digest != facts.probe_receipt_digest
        or artifact.operator_approval_digest != facts.approval_digest
        or artifact.operator_valid_until != facts.valid_until
        or role.backend_version != facts.engine_version
        or artifact.dependencies != dict(facts.dependencies)
    ):
        raise ValueError("operator local policy does not match the committed role")

    if (not worker.status or not worker_matches_artifact_platform(worker, facts.platform)
        or not worker_claims_approval(worker.status.pd_execution_features, facts.approval_digest)):
        raise ValueError("authenticated Worker did not supply this protected role approval")

    devices = worker.status.gpu_devices if worker.status else ()
    matches = [
        gpu for gpu in devices or ()
        if gpu.index == member.gpu_indexes[0]
        and (gpu.vendor or "").lower() == "nvidia" and gpu.type == "cuda"
    ]
    if len(matches) != 1:
        raise ValueError("actual assigned single GPU is unavailable")
    uuid = matches[0].uuid
    if not isinstance(uuid, str) or not re.fullmatch(
        r"GPU-[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", uuid
    ) or sum(gpu.uuid == uuid for gpu in devices) != 1:
        raise ValueError("actual assigned GPU has no unique supported UUID")
    return OperatorLaunch(
        actor, scope, member.role, member.model_id, member.group_id, member.spec_digest,
        member.pd_revision_id, execution.revision, plan.catalog_digest, uuid, facts,
    )


class OperatorWorkerAuthority:
    """Only a normal trusted Worker owner can install this dormant adapter."""

    def __init__(self, policy: Path | None, clientset, clock=time):
        self._policy = policy
        self._client = clientset
        self._clock = clock

    def bind(self, *, instance_id: int, actor: ModelInstanceLaunchIdentity,
             allow_running: bool = False) -> OperatorLaunch:
        if not self._policy or not isinstance(actor, ModelInstanceLaunchIdentity):
            raise ValueError("operator protected execution is disabled")
        if actor.instance_id != instance_id or instance_id <= 0:
            raise ValueError("operator launch expects the trusted Worker actor identity")
        registry = parse_operator_policy(_read_operator_file(str(self._policy)))
        def current():
            return self._client.model_instances.get(
                id=instance_id, use_cache=False, check_configuration=True
            )
        member = current()
        if _actor(member, allow_running=allow_running) != actor:
            raise ValueError("operator Worker actor changed before execution")
        worker = self._client.workers.get(id=actor.worker_id, use_cache=False)
        execution = self._client.model_instances.get_pd_execution_config(id=instance_id)
        bound = _bind(registry, member, worker, execution, int(self._clock()), allow_running=allow_running)
        if _bind(registry, current(), worker, execution, int(self._clock()),
                 allow_running=allow_running) != bound:
            raise ValueError("operator Worker actor changed while reading execution")
        return bound

    def require_workload(self, bound: OperatorLaunch, item):
        """Require the actual registered managed manifest authority before any create."""
        from gpustack.schemas.models import ModelInstanceWorkload

        self.revalidate(bound)
        member = self._client.model_instances.get(
            id=bound.actor.instance_id, use_cache=False, check_configuration=True,
        )
        manifest = member.distributed_servers
        if (
            _actor(member) != bound.actor or member.group_id != bound.group_id
            or member.pd_revision_id != bound.revision_id or member.spec_digest != bound.spec_digest
            or not isinstance(item, ModelInstanceWorkload)
            or not manifest or manifest.orchestration_mode != "managed"
            or item.worker_id != bound.actor.worker_id
            or any(workload.worker_id != item.worker_id for workload in manifest.workloads or ())
            or sum(workload == item for workload in manifest.workloads or ()) != 1
        ):
            raise ValueError("operator workload not in the current local managed manifest")

    def revalidate(self, bound: OperatorLaunch, *, for_readiness=False) -> None:
        if bound != self.bind(instance_id=bound.actor.instance_id, actor=bound.actor,
                              allow_running=for_readiness):
            raise ValueError("operator launch pin/role/revision/epoch changed before start")
