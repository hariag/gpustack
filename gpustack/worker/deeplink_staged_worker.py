"""Normal Worker lifecycle boundaries for explicitly installed staged owners.

The owner is trusted Worker code, not a command or plugin from model inputs.
The Scheduler stays closed until an integrated owner is available.
"""

from typing import Protocol

from gpustack_runtime.deployer import get_workload

from gpustack.schemas.deeplink import DeepLinkBW150LocalStagedLab
from gpustack.schemas.deeplink_staged_host import BW150StagedRoleStartV1
from gpustack.schemas.models import (
    BackendEnum,
    ModelInstance,
    ModelInstanceStateEnum as State,
)
from gpustack.utils.model_instance_workers import get_model_instance_workloads
from gpustack.worker.deeplink_bw150_worker import ACTIVE_STATES, same_native_attempt

from gpustack.worker.deeplink_bw150_identity import STAGED_BACKEND


class StagedRuntimeOwner(Protocol):
    """An installed runtime owner must revalidate immediately before create."""

    def accepts(self, instance, model) -> bool: ...
    def start(self, manager, current, inputs, metadata, *, still_starting) -> None: ...
    def stop(self, instance_id: int, attempt: int) -> bool | None: ...
    def stop_deleted(self, instance_id: int, attempt: int) -> bool | None: ...


def staged_model_for_worker(manager, instance):
    owner = getattr(manager, "_staged_bw150_runtime", None)
    if (
        owner is None
        or instance.worker_id != manager._worker_id
        or instance.role not in ("prefill", "decode")
        or instance.pd_revision_id is None
        or instance.spans_workers
        or get_model_instance_workloads(instance) is not None
    ):
        return None
    model = manager._clientset.models.get(id=instance.model_id, use_cache=False)
    if isinstance(
        getattr(
            getattr(model, "disaggregation", None), "deeplink_staged_profile", None
        ),
        DeepLinkBW150LocalStagedLab,
    ) and owner.accepts(instance, model):
        return model
    return None


def _api_port(current):
    if (
        type(current.port) is not int
        or not 1024 <= current.port <= 65535
        or current.ports != [current.port]
        or current.named_ports
    ):
        raise ValueError("staged role requires exactly one allocated API port")
    return current.port


def _prepare(manager, current, model):
    api = manager._clientset.model_instances
    attempt = current.restart_count or 0
    prep = api.prepare_staged_bw150_v1(current.id, attempt)
    if (
        prep.model_instance_id != current.id
        or prep.model_id != current.model_id
        or prep.revision_id != current.pd_revision_id
        or prep.role != current.role
        or prep.restart_count != attempt
        or current.group_id != f"{prep.model_id}-{prep.execution_id}"
        or prep.transport != "dlslime-staged-host"
        or prep.named_port_bands
    ):
        raise ValueError("staged BW150 preparation does not match the Worker attempt")
    manager._assign_ports(current, model, BackendEnum.VLLM)
    _api_port(current)
    manager._report_model_instance(
        current,
        fence_assignment=True,
        state=State.INITIALIZING,
        port=current.port,
        ports=current.ports,
        named_ports=current.named_ports,
    )


def same_staged_start(first, latest):
    if not isinstance(first, BW150StagedRoleStartV1) or not isinstance(
        latest, BW150StagedRoleStartV1
    ):
        return False
    a, b = first.role_binding, latest.role_binding
    ignored = {"received_at", "server_sequence"}
    return (
        first.model_dump(exclude={"role_binding"})
        == latest.model_dump(exclude={"role_binding"})
        and a.model_dump(exclude=ignored) == b.model_dump(exclude=ignored)
        and a.server_sequence <= b.server_sequence
        and a.received_at <= b.received_at
    )


def _start(manager, current, owner):
    api = manager._clientset.model_instances
    attempt = current.restart_count or 0
    start = api.read_staged_bw150_start_v1(current.id, attempt)
    binding = start.role_binding
    if (
        not isinstance(start, BW150StagedRoleStartV1)
        or start.model_instance_id != current.id
        or start.model_id != current.model_id
        or start.revision_id != current.pd_revision_id
        or binding.role != current.role
        or binding.worker_id != manager._worker_id
        or current.gpu_indexes != [binding.device.gpu_index]
        or start.restart_count != attempt
        or start.resolved_model_path != current.resolved_path
        or current.group_id != f"{start.model_id}-{start.execution_id}"
        or start.ports.api != _api_port(current)
        or current.worker_ip != "127.0.0.1"
    ):
        raise ValueError("staged BW150 start inputs do not match the Worker attempt")
    metadata = current.get_deployment_metadata(manager._worker_id)
    if metadata is None or metadata.distributed:
        raise ValueError("staged BW150 requires a local Worker workload identity")

    def still_starting():
        latest = api.get(id=current.id, use_cache=False)
        return (
            latest is not None
            and same_native_attempt(current, latest, manager._worker_id)
            and same_staged_start(
                start, api.read_staged_bw150_start_v1(current.id, attempt)
            )
        )

    # The installed owner checks this again after expensive input/tree review.
    if still_starting():
        owner.start(manager, current, start, metadata, still_starting=still_starting)


def advance_staged_bw150_lifecycle(manager, observed, model):
    """Use the same ordinary Worker event and per-instance creation lock."""
    owner = getattr(manager, "_staged_bw150_runtime", None)
    if owner is None:
        raise ValueError("staged BW150 runtime owner is not installed")
    if observed.state not in ACTIVE_STATES or observed.state in (
        State.INITIALIZING,
        State.DOWNLOADING,
    ):
        return
    with manager._model_instance_start_lock:
        if observed.id in manager._starting_model_instances:
            return
        manager._starting_model_instances.add(observed.id)
    current = None
    try:
        now = manager._clientset.model_instances.get(id=observed.id, use_cache=False)
        if now is None or not same_native_attempt(observed, now, manager._worker_id):
            return
        current = ModelInstance.model_validate(now)
        if not owner.accepts(current, model):
            raise ValueError("staged BW150 assignment outside installed owner scope")
        if current.state == State.SCHEDULED:
            _prepare(manager, current, model)
        elif current.state == State.STARTING:
            _start(manager, current, owner)
    except Exception as exc:
        if current is None:
            raise
        latest = manager._clientset.model_instances.get(id=current.id, use_cache=False)
        if latest is not None and same_native_attempt(
            current, latest, manager._worker_id
        ):
            manager._handle_model_instance_launch_failure(current, exc)
    finally:
        with manager._model_instance_start_lock:
            manager._starting_model_instances.discard(observed.id)


def stop_staged_bw150_owned(manager, instance, *, permanent=False):
    """True: owner cleaned. False: wait or require explicit orphan reconciliation."""
    if instance.role not in ("prefill", "decode"):
        return None
    owner = getattr(manager, "_staged_bw150_runtime", None)
    if owner is not None:
        stopped = (
            owner.stop_deleted(instance.id, instance.restart_count or 0)
            if permanent
            else owner.stop(instance.id, instance.restart_count or 0)
        )
        if stopped is not None:
            return stopped
    metadata = instance.get_deployment_metadata(manager._worker_id)
    if metadata is not None:
        actual = get_workload(metadata.name)
        if (
            actual is not None
            and (actual.labels or {}).get("gpustack.ai/native-backend")
            == STAGED_BACKEND
        ):
            # A Worker restart must not reap an unowned staged packet/sidecar.
            return False
    return None
