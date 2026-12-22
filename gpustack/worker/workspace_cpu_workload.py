"""Plan a narrow, explicitly enrolled CPU inference workload."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import PurePosixPath

from gpustack_runtime.deployer import (
    ContainerCapabilities,
    ContainerMountModeEnum,
    ContainerMountVolume,
    ContainerProfileEnum,
    ContainerRestartPolicyEnum,
    WorkloadPlan,
)

from gpustack_runtime.deployer.__types__ import ContainerImagePullPolicyEnum

from gpustack.worker.workspace_cpu_profile import (
    CPUEnrollment,
    CPUProfileRefused,
    CPUSchedule,
    cpu_execution_labels,
)


@dataclass(frozen=True)
class PrivateDockerPolicy:
    """Read from a verified, dedicated Worker-local Docker endpoint."""

    default_runtime: str
    mirroring_enabled: bool
    dedicated_loopback: bool
    resolved_local_image: str


@dataclass(frozen=True)
class ProtectedPayload:
    """Operator-approved canonical bind pairs and identity, not a model request."""

    run_as_user: int
    run_as_group: int
    readonly_binds: frozenset[tuple[str, str]]


def _safe_absolute_path(path: str) -> bool:
    pure = PurePosixPath(path)
    return pure.is_absolute() and str(pure) == path and ".." not in pure.parts


def _allowed_bind(mount, approved: frozenset[tuple[str, str]]) -> tuple[str, str]:
    volume = mount.volume
    if (
        not isinstance(volume, ContainerMountVolume)
        or not isinstance(volume.host_path, str)
        or not _safe_absolute_path(volume.host_path)
        or not _safe_absolute_path(mount.path)
        or mount.mode != ContainerMountModeEnum.ROX
        or mount.subpath is not None
        or (volume.host_path, mount.path) not in approved
    ):
        raise CPUProfileRefused("protected workload mount not approved")
    return volume.host_path, mount.path


def _validate_isolated_workload(workload: WorkloadPlan) -> None:
    if (
        len(workload.containers or []) != 1
        or workload.host_ipc
        or workload.host_pid
        or workload.pid_shared
        or workload.sysctls
        or workload.fs_group is not None
        or workload.instance_type is not None
    ):
        raise CPUProfileRefused("unsupported protected workload topology")


def restrict_cpu_workload(
    workload: WorkloadPlan,
    *,
    enrollment: CPUEnrollment | None,
    placement: CPUSchedule,
    runtime: PrivateDockerPolicy,
    payload: ProtectedPayload,
) -> WorkloadPlan:
    """Return a fresh narrow OCI proposal or refuse; do not start a workload.

    A production caller must first resolve file ownership and symlink-safe
    canonical sources beneath an operator-owned asset root. It must verify
    daemon isolation and not infer it from a client field. Retain the existing
    authenticated placement and container-generation fence until completion.
    """
    labels = cpu_execution_labels(enrollment, placement)
    if not labels:
        return workload
    if (
        runtime.default_runtime != "runc"
        or runtime.mirroring_enabled is not False
        or runtime.dedicated_loopback is not True
        or runtime.resolved_local_image != enrollment.image_id
        or payload.run_as_user <= 0
        or payload.run_as_group <= 0
    ):
        raise CPUProfileRefused("protected runtime is not eligible")
    _validate_isolated_workload(workload)
    container = workload.containers[0]
    if (
        container.profile != ContainerProfileEnum.RUN
        or container.execution is None
        or container.execution.command_script
        or container.files
        or container.rdma
        or set(container.resources or {}) - {"cpu", "memory"}
    ):
        raise CPUProfileRefused("protected workload execution is not eligible")
    bound = [_allowed_bind(m, payload.readonly_binds) for m in container.mounts or []]
    if len(bound) != len(set(bound)) or frozenset(bound) != payload.readonly_binds:
        raise CPUProfileRefused("protected workload binds do not match enrollment")
    runtime_container = replace(
        container,
        image=runtime.resolved_local_image,
        image_pull_policy=ContainerImagePullPolicyEnum.NEVER,
        restart_policy=ContainerRestartPolicyEnum.NEVER,
        execution=replace(
            container.execution,
            privileged=False,
            readonly_rootfs=True,
            run_as_user=payload.run_as_user,
            run_as_group=payload.run_as_group,
            capabilities=ContainerCapabilities(drop=["ALL"]),
        ),
    )
    return replace(
        workload,
        host_ipc=False,
        host_pid=False,
        pid_shared=False,
        labels={**(workload.labels or {}), **labels},
        containers=[runtime_container],
    )
