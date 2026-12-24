"""Operator-installed isolated staged owner; no model-selected code or network."""

import os
import socket
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from uuid import UUID

from gpustack_runtime import envs as runtime_envs
from gpustack_runtime.deployer import create_workload, delete_workload, get_workload
from gpustack_runtime.deployer.docker import DockerDeployer, DockerWorkloadPlan

from gpustack.api.exceptions import HTTPException
from gpustack.schemas.deeplink import DeepLinkBW150LocalStagedLab
from gpustack.schemas.deeplink_staged_host import (
    BW150StagedRoleStartV1,
    BW150StagedScheduledPair,
)
from gpustack.schemas.models import ModelInstanceStateEnum as State
from gpustack.server.pd.deeplink_artifacts import profile_digest
from gpustack.utils.runtime import transform_workload_plan
from gpustack.worker.backends.deeplink_bw150_staged import (
    BW150VerifiedStagedInputs,
    _safe_dir,
    _overlap,
    staged_bw150_cdi_role_workload,
)
from gpustack.worker.deeplink_bw150_worker import (
    OWNER_LABEL,
    SPEC_ENV,
    _configured_hygon_cdi,
    same_native_attempt,
)
from gpustack.worker.deeplink_staged_worker import STAGED_BACKEND


@dataclass(frozen=True)
class StagedRoleScope:
    instance_id: int
    restart_count: int
    control_dir: str
    stage_dir: str


@dataclass(frozen=True)
class StagedWorkerMaterial:
    inputs: BW150VerifiedStagedInputs
    model_id: int
    revision_id: int
    execution_id: str
    worker_id: int
    worker_uuid: str
    worker_generation: UUID
    prefill: StagedRoleScope
    decode: StagedRoleScope
    runtime_uid: int
    runtime_gid: int
    render_gid: int

    def role_scope(self, role: str) -> StagedRoleScope:
        if role == "prefill":
            return self.prefill
        if role == "decode":
            return self.decode
        raise ValueError("invalid staged owner role")

    def validate(self):
        if (
            any(
                type(v) is not int or v <= 0
                for v in (
                    self.model_id,
                    self.revision_id,
                    self.worker_id,
                    self.prefill.instance_id,
                    self.decode.instance_id,
                    self.runtime_uid,
                    self.runtime_gid,
                    self.render_gid,
                )
            )
            or any(
                type(s.restart_count) is not int or s.restart_count < 0
                for s in (self.prefill, self.decode)
            )
            or self.prefill.instance_id == self.decode.instance_id
            or not self.execution_id
            or not self.worker_uuid
            or not isinstance(self.worker_generation, UUID)
            or self.runtime_uid != os.geteuid()
            or self.runtime_gid != os.getegid()
            or self.render_gid not in os.getgroups()
        ):
            raise ValueError("invalid reviewed staged Worker scope or nonroot identity")
        dirs = [
            _safe_dir(path)
            for role in (self.prefill, self.decode)
            for path in (role.control_dir, role.stage_dir)
        ]
        reviewed = (
            Path(self.inputs.plugin_dir).resolve(),
            Path(self.inputs.sdk_path).resolve(),
            Path(self.inputs.sidecar_program).resolve(),
        )
        for i, directory in enumerate(dirs):
            meta = directory.stat()
            if (
                (meta.st_uid, meta.st_gid) != (self.runtime_uid, self.runtime_gid)
                or meta.st_mode & 0o777 != 0o700
                or any(directory.iterdir())
                or any(_overlap(directory, item) for item in reviewed)
                or any(_overlap(directory, other) for other in dirs[i + 1 :])
            ):
                raise ValueError(
                    "staged Worker requires four fresh disjoint private directories"
                )


@dataclass(frozen=True)
class StagedSidecarContext:
    start: BW150StagedRoleStartV1
    workload_name: str
    inputs: BW150VerifiedStagedInputs
    control_dir: Path
    stage_dir: Path
    current: Callable[[], BW150StagedRoleStartV1 | None]
    drained: Callable[[object], bool]


@dataclass
class _Owned:
    manager: object
    row: object
    start: BW150StagedRoleStartV1
    name: str
    identity: str
    sidecar: object = None
    stopping: bool = False


class IsolatedStagedRuntimeOwner:
    """Own precisely the configured pair during a single isolated Worker lifetime."""

    def __init__(
        self, material: StagedWorkerMaterial, *, sidecar_factory, healthy, drained
    ):
        material.validate()
        if not all(callable(v) for v in (sidecar_factory, healthy, drained)):
            raise ValueError(
                "staged owner requires trusted sidecar and health/drain callbacks"
            )
        self._material = material
        self._sidecar_factory, self._healthy, self._drained = (
            sidecar_factory,
            healthy,
            drained,
        )
        self._owned = {}

    def accepts(self, instance, model) -> bool:
        m = self._material
        profile = getattr(
            getattr(model, "disaggregation", None), "deeplink_staged_profile", None
        )
        if not isinstance(
            profile, DeepLinkBW150LocalStagedLab
        ) or instance.role not in ("prefill", "decode"):
            return False
        scope = m.role_scope(instance.role)
        return (
            model.id == instance.model_id == m.model_id
            and instance.worker_id == m.worker_id
            and instance.worker_ip == "127.0.0.1"
            and instance.pd_revision_id == m.revision_id
            and instance.group_id == f"{m.model_id}-{m.execution_id}"
            and instance.id == scope.instance_id
            and (instance.restart_count or 0) == scope.restart_count
            and profile_digest(profile) == m.inputs.profile_digest
        )

    @staticmethod
    def _owns(actual, entry: _Owned) -> bool:
        labels = getattr(actual, "labels", None) or {}
        return (
            actual is not None
            and getattr(actual, "name", None) == entry.name
            and labels.get(OWNER_LABEL) == entry.identity
            and labels.get("gpustack.ai/native-backend") == STAGED_BACKEND
        )

    def start(self, manager, current, start, metadata, *, still_starting):
        m = self._material
        if not isinstance(start, BW150StagedRoleStartV1):
            raise ValueError("staged owner requires typed start authority")
        binding = start.role_binding
        scope = m.role_scope(binding.role)
        if (
            start.model_id != m.model_id
            or start.revision_id != m.revision_id
            or start.execution_id != m.execution_id
            or manager._worker_id != m.worker_id
            or binding.worker_id != m.worker_id
            or binding.worker_uuid != m.worker_uuid
            or binding.server_generation != m.worker_generation
            or current.worker_ip != "127.0.0.1"
            or current.role != binding.role
            or start.model_instance_id != current.id
            or current.id != scope.instance_id
            or start.restart_count != scope.restart_count
            or (current.restart_count or 0) != scope.restart_count
            or binding.artifact.profile_digest != m.inputs.profile_digest
        ):
            raise ValueError("staged start is outside the reviewed Worker assignment")
        if _overlap(Path(scope.control_dir), Path(start.resolved_model_path).resolve()):
            raise ValueError("staged control directory overlaps reviewed model")
        key = (current.id, start.restart_count)
        old = self._owned.get(key)
        actual = get_workload(metadata.name)
        if old is not None:
            if old.stopping or not self._owns(actual, old):
                raise ValueError(
                    "staged attempt needs explicit retirement before start"
                )
            if not still_starting():
                return
            return
        if actual is not None:
            raise ValueError("unowned staged workload must be explicitly reconciled")
        if (
            runtime_envs.GPUSTACK_RUNTIME_DEPLOY.lower() != "docker"
            or not os.environ.get(SPEC_ENV)
        ):
            raise ValueError("staged owner requires explicit local Docker CDI")
        deployer = DockerDeployer()
        if not deployer.is_supported() or deployer._client is None:
            raise ValueError("staged Docker daemon unavailable")
        daemon = deployer._client
        devices = _configured_hygon_cdi(os.environ[SPEC_ENV], daemon)
        image = daemon.images.get(binding.artifact.image_config_digest)
        plan = staged_bw150_cdi_role_workload(
            start,
            inputs=m.inputs,
            image_id=image.id,
            image_labels=image.labels or {},
            configured_cdi_devices=devices,
            served_model=current.model_name,
            workload_name=metadata.name,
            stage_dir=scope.stage_dir,
            source_generation=f"{m.worker_generation}/{m.prefill.restart_count}",
            runtime_uid=m.runtime_uid,
            runtime_gid=m.runtime_gid,
            render_gid=m.render_gid,
        )
        snapshot = deepcopy(plan.__dict__)
        transformed = transform_workload_plan(manager._config, plan)
        if not isinstance(transformed, DockerWorkloadPlan) or any(
            getattr(transformed, key, None) != value for key, value in snapshot.items()
        ):
            raise ValueError("staged plan transformed outside reviewed Docker boundary")
        if not still_starting():
            return
        if get_workload(metadata.name) is not None:
            raise ValueError("staged workload name became occupied before create")
        if not still_starting():
            return
        entry = _Owned(
            manager=manager,
            row=current,
            start=start,
            name=metadata.name,
            identity=plan.labels[OWNER_LABEL],
        )
        # Record ownership before create: a partial create must remain reappable.
        self._owned[key] = entry
        create_workload(transformed)
        manager._start_container_log_persistence(current)

    def _current(self, entry: _Owned):
        if entry.stopping:
            return None
        row = entry.row
        api = entry.manager._clientset.model_instances
        actual = get_workload(entry.name)
        if not self._owns(actual, entry):
            return None
        try:
            current = api.get(id=row.id, use_cache=False)
        except HTTPException:
            return None
        if (
            current is None
            or current.state != State.RUNNING
            or current.draining_since is not None
            or not same_native_attempt(
                row,
                current.model_copy(update={"state": row.state}),
                entry.manager._worker_id,
            )
            or not self._healthy(current, actual)
        ):
            return None
        start = entry.start
        try:
            proof = api.get_staged_bw150_active_proof_v1(
                row.id, start.restart_count, start.ports.api
            )
        except HTTPException:
            return None
        if not isinstance(proof, BW150StagedScheduledPair):
            return None
        bound = getattr(proof.pair, start.role_binding.role)
        a = start.role_binding
        # The sealed proof may precede the start read heartbeat; all immutable
        # binding fields must be identical and current authority was rechecked.
        ignored = {"received_at", "server_sequence"}
        if (
            proof.model_id != start.model_id
            or proof.revision_id != start.revision_id
            or proof.execution_id != start.execution_id
            or getattr(proof, f"{a.role}_instance_id") != row.id
            or bound.model_dump(exclude=ignored) != a.model_dump(exclude=ignored)
        ):
            return None
        return start

    def sidecar_for_running_attempt(self, instance_id: int, attempt: int):
        entry = self._owned.get((instance_id, attempt))
        if entry is None or self._current(entry) is None:
            raise ValueError("staged sidecar requires actual owned RUNNING role proof")
        if entry.sidecar is None:
            scope = self._material.role_scope(entry.start.role_binding.role)
            context = StagedSidecarContext(
                start=entry.start,
                workload_name=entry.name,
                inputs=self._material.inputs,
                control_dir=Path(scope.control_dir),
                stage_dir=Path(scope.stage_dir),
                current=lambda: self._current(entry),
                drained=lambda request: self._drained(instance_id, attempt, request),
            )
            entry.sidecar = self._sidecar_factory(context)
        return entry.sidecar

    def role_stopped(self, instance_id: int, attempt: int) -> bool:
        entry = self._owned.get((instance_id, attempt))
        return entry is not None and get_workload(entry.name) is None

    def stop_deleted(self, instance_id: int, attempt: int) -> bool | None:
        """Permanent deletion may drain exact owned older attempts, never newer."""
        keys = sorted(key for key in self._owned if key[0] == instance_id)
        if not keys:
            return None
        if any(owned_attempt > attempt for _, owned_attempt in keys):
            # A stale deletion cannot stop a newer attempt.
            return False
        for key in keys:
            if self.stop(*key) is not True:
                return False
        return True

    def stop(self, instance_id: int, attempt: int) -> bool | None:
        key = (instance_id, attempt)
        entry = self._owned.get(key)
        if entry is None:
            return None
        entry.stopping = True
        # Stop issuing/reading packets first. A drain-aware sidecar must keep
        # files in use until all leases and the engine have been quiesced.
        if entry.sidecar is not None:
            entry.sidecar.close()
        actual = get_workload(entry.name)
        if actual is not None:
            if not self._owns(actual, entry):
                return False
            delete_workload(entry.name)
        if get_workload(entry.name) is not None:
            return False
        if entry.sidecar is not None and entry.sidecar.close() != []:
            return False
        del self._owned[key]
        return True


def install_isolated_staged_owner(
    manager, material, *, worker_ip, embedded, sidecar_factory, healthy, drained
):
    """Trusted bootstrap only; never read owner code paths from model inputs."""
    if (
        getattr(manager, "_staged_bw150_runtime", None) is not None
        or manager._worker_id != material.worker_id
        or worker_ip != "127.0.0.1"
        or embedded
        or {name for _, name in socket.if_nameindex()} != {"lo"}
    ):
        raise ValueError("staged owner requires standalone isolated loopback Worker")
    owner = IsolatedStagedRuntimeOwner(
        material, sidecar_factory=sidecar_factory, healthy=healthy, drained=drained
    )
    manager._staged_bw150_runtime = owner
    return owner
