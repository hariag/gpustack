"""Opt-in, local reviewed native BW150 use of the normal Worker lifecycle."""

import base64
import hashlib
import json
import os
import stat
from pathlib import Path

import yaml
from gpustack_runtime import envs as runtime_envs
from gpustack_runtime.deployer import create_workload, get_workload
from gpustack_runtime.deployer.docker import DockerDeployer

from gpustack.schemas.deeplink import DeepLinkBW150LocalPD
from gpustack.schemas.models import (
    BackendEnum,
    ModelInstance,
    ModelInstanceStateEnum as State,
)
from gpustack.utils.model_instance_workers import get_model_instance_workloads
from gpustack.utils.runtime import transform_workload_plan
from gpustack.worker.backends.deeplink_bw150 import native_bw150_cdi_role_workload
from gpustack.worker.deeplink_native_ports import native_bw150_reserved_ports

SPEC_ENV = "GPUSTACK_DEEPLINK_BW150_CDI_SPEC_FILE"
OWNER_LABEL = "gpustack.ai/deeplink-native-binding"
ACTIVE_STATES = frozenset(
    (State.SCHEDULED, State.INITIALIZING, State.DOWNLOADING, State.STARTING)
)
MAX_CDI_BYTES = 1 << 20


def native_model_for_worker(clientset, instance):
    """Only inspect native-capable, opt-in local P/D assignments."""
    if (
        not os.environ.get(SPEC_ENV)
        or instance.role not in ("prefill", "decode")
        or instance.pd_revision_id is None
        or instance.spans_workers
        or get_model_instance_workloads(instance) is not None
    ):
        return None
    model = clientset.models.get(id=instance.model_id, use_cache=False)
    if isinstance(
        getattr(model.disaggregation, "deeplink_staged_profile", None),
        DeepLinkBW150LocalPD,
    ):
        return model
    return None


def _configured_hygon_cdi(path, daemon):
    path = Path(path)
    dirs = tuple(
        Path(directory).resolve()
        for directory in daemon.info().get("CDISpecDirs") or ()
    )
    if not path.is_absolute() or path.parent.resolve() not in dirs:
        raise ValueError(
            "native BW150 CDI spec is not in a configured Docker directory"
        )
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as spec:
        meta = os.fstat(spec.fileno())
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_mode & 0o022
            or meta.st_uid not in (0, os.geteuid())
            or meta.st_size > MAX_CDI_BYTES
        ):
            raise ValueError("native BW150 CDI spec must be a reviewed regular file")
        payload = spec.read(MAX_CDI_BYTES + 1)
    if len(payload) > MAX_CDI_BYTES:
        raise ValueError("native BW150 CDI spec must be bounded")
    cdi = yaml.safe_load(payload)
    if not isinstance(cdi, dict) or cdi.get("kind") != "hygon.com/dcu":
        raise ValueError("native BW150 CDI spec must be for official Hygon devices")
    devices = cdi.get("devices")
    if not isinstance(devices, list):
        raise ValueError("native BW150 CDI spec has no device list")
    return frozenset(
        "hygon.com/dcu=" + item["name"]
        for item in devices
        if isinstance(item, dict)
        and isinstance(item.get("name"), str)
        and item["name"].startswith("GPU-")
    )


def _local_plan(start, metadata, worker_ip, served_model):
    if runtime_envs.GPUSTACK_RUNTIME_DEPLOY.lower() != "docker":
        raise ValueError(
            "native BW150 needs a Worker explicitly using the Docker runtime"
        )
    deployer = DockerDeployer()
    if not deployer.is_supported() or deployer._client is None:
        raise ValueError("native BW150 Docker runtime unavailable")
    daemon = deployer._client
    configured_devices = _configured_hygon_cdi(os.environ[SPEC_ENV], daemon)
    image = daemon.images.get(start.inputs.role_binding.artifact.image_config_digest)
    return native_bw150_cdi_role_workload(
        start,
        image_id=image.id,
        image_labels=image.labels or {},
        configured_cdi_devices=configured_devices,
        served_model=served_model,
        workload_name=metadata.name,
        listen_address=worker_ip,
    )


def same_native_attempt(observed, current, worker_id):
    return (
        current.worker_id == observed.worker_id == worker_id
        and current.id == observed.id
        and current.model_id == observed.model_id
        and current.pd_revision_id == observed.pd_revision_id
        and current.group_id == observed.group_id
        and current.role == observed.role
        and current.name == observed.name
        and current.worker_ip == observed.worker_ip
        and current.gpu_indexes == observed.gpu_indexes
        and current.port == observed.port
        and current.ports == observed.ports
        and current.named_ports == observed.named_ports
        and current.resolved_path == observed.resolved_path
        and (current.restart_count or 0) == (observed.restart_count or 0)
        and current.draining_since is None
        and current.state == observed.state
    )


def _prepare(manager, current, model):
    api = manager._clientset.model_instances
    attempt = current.restart_count or 0
    prep = api.prepare_native_bw150_v1(current.id, attempt)
    if (
        prep.model_instance_id != current.id
        or prep.model_id != current.model_id
        or prep.revision_id != current.pd_revision_id
        or prep.role != current.role
        or prep.restart_count != attempt
        or current.group_id != f"{prep.model_id}-{prep.execution_id}"
    ):
        raise ValueError("native BW150 preparation does not match the Worker attempt")
    manager._assign_ports(current, model, BackendEnum.VLLM)
    native_bw150_reserved_ports(current)
    manager._report_model_instance(
        current,
        fence_assignment=True,
        state=State.INITIALIZING,
        port=current.port,
        ports=current.ports,
        named_ports=current.named_ports,
    )


def _same_start_inputs(first, latest):
    a, b = first.inputs.role_binding, latest.inputs.role_binding
    ignored = {"received_at", "server_sequence"}
    return (
        first.model_dump(exclude={"inputs": {"role_binding"}})
        == latest.model_dump(exclude={"inputs": {"role_binding"}})
        and a.model_dump(exclude=ignored) == b.model_dump(exclude=ignored)
        and a.server_sequence <= b.server_sequence
        and a.received_at <= b.received_at
    )


def native_bw150_attempt_label(
    instance_id: int, revision_id: int, execution_id: str, restart_count: int
) -> str:
    """Encode the complete launch identity within the runtime label grammar."""
    material = json.dumps(
        [instance_id, revision_id, execution_id, restart_count],
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("ascii")
    encoded = base64.b32encode(hashlib.sha256(material).digest()).decode("ascii")
    return "v1-" + encoded.rstrip("=").lower()


def _start(manager, current):
    api = manager._clientset.model_instances
    attempt = current.restart_count or 0
    start = api.read_native_bw150_start_v1(current.id, attempt)
    inputs = start.inputs
    if (
        inputs.model_instance_id != current.id
        or inputs.model_id != current.model_id
        or inputs.revision_id != current.pd_revision_id
        or inputs.role_binding.role != current.role
        or inputs.role_binding.worker_id != manager._worker_id
        or current.gpu_indexes != [inputs.role_binding.device.gpu_index]
        or start.restart_count != attempt
        or start.resolved_model_path != current.resolved_path
        or current.group_id != f"{inputs.model_id}-{inputs.execution_id}"
        or inputs.ports != native_bw150_reserved_ports(current)
    ):
        raise ValueError("native BW150 start inputs do not match the Worker attempt")
    metadata = current.get_deployment_metadata(manager._worker_id)
    if metadata is None or metadata.distributed:
        raise ValueError("native BW150 role must use a local Worker workload identity")
    identity = native_bw150_attempt_label(
        current.id, inputs.revision_id, inputs.execution_id, attempt
    )
    existing = get_workload(metadata.name)
    if existing is not None:
        if (existing.labels or {}).get(OWNER_LABEL) != identity:
            raise ValueError("native BW150 existing workload identity mismatch")
        return
    plan = _local_plan(start, metadata, current.worker_ip, current.model_name)
    plan.labels = {**(plan.labels or {}), OWNER_LABEL: identity}
    # Hashing a model can outlive the triggering watch event. Re-read the
    # authoritative attempt immediately before using standard runtime creation.
    latest = api.get(id=current.id, use_cache=False)
    if not same_native_attempt(current, latest, manager._worker_id):
        return
    if not _same_start_inputs(
        start, api.read_native_bw150_start_v1(current.id, attempt)
    ):
        return
    create_workload(transform_workload_plan(manager._config, plan))
    manager._start_container_log_persistence(current)


def advance_native_bw150_lifecycle(manager, observed, model):
    """Handle one authoritative local event using existing Worker reaping state."""
    if observed.state not in ACTIVE_STATES:
        return
    if observed.state in (State.INITIALIZING, State.DOWNLOADING):
        return
    with manager._model_instance_start_lock:
        if observed.id in manager._starting_model_instances:
            return
        manager._starting_model_instances.add(observed.id)
    current = None
    try:
        now = manager._clientset.model_instances.get(id=observed.id, use_cache=False)
        if not same_native_attempt(observed, now, manager._worker_id):
            return
        current = ModelInstance.model_validate(now)
        if current.state == State.SCHEDULED:
            _prepare(manager, current, model)
        elif current.state == State.STARTING:
            _start(manager, current)
    except Exception as exc:
        if current is None:
            raise
        else:
            latest = manager._clientset.model_instances.get(
                id=current.id, use_cache=False
            )
            if same_native_attempt(current, latest, manager._worker_id):
                manager._handle_model_instance_launch_failure(current, exc)
    finally:
        with manager._model_instance_start_lock:
            manager._starting_model_instances.discard(observed.id)
