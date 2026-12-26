"""Private final Docker create/start fence for the enrolled CPU pilot."""

from __future__ import annotations

from copy import copy
import inspect
import re


from gpustack_runtime import envs
from gpustack_runtime.deployer.docker import DockerDeployer

from gpustack.worker.workspace_cpu_profile import CPUProfileRefused


def workload_docker_contract() -> None:
    hooks = {
        "_prepare_mirrored_deployment": ("self",),
        "_create_pause_container": ("self", "workload"),
        "_start_containers": ("container", "force"),
    }
    for name, params in hooks.items():
        method = getattr(DockerDeployer, name, None)
        if method is None or tuple(inspect.signature(method).parameters) != params:
            raise CPUProfileRefused("unsupported private Docker runtime contract")


def _force_privilege_boundary(options, user) -> dict:
    return {
        **options,
        "runtime": "runc",
        "privileged": False,
        "devices": [],
        "device_requests": [],
        "device_cgroup_rules": [],
        "cap_add": [],
        "cap_drop": ["ALL"],
        "group_add": [],
        "ipc_mode": "private",
        "pid_mode": "",
        "read_only": True,
        "security_opt": ["no-new-privileges:true"],
        "user": user,
    }


def _reject_create_extras(options, approved) -> None:
    mounted = {
        (m.get("Source"), m.get("Target"))
        for m in options.get("mounts") or []
        if m.get("Type") == "bind" and m.get("ReadOnly") is True
    }
    if (
        mounted != approved
        or len(options.get("mounts") or []) != len(approved)
        or options.get("volumes")
        or options.get("volumes_from")
        or options.get("tmpfs")
        or options.get("sysctls")
    ):
        raise CPUProfileRefused("Docker plan added an unexpected host exposure")


def _matches_live_inspection(attrs, *, user, mounts) -> bool:
    config, host = attrs.get("Config") or {}, attrs.get("HostConfig") or {}
    inspected = attrs.get("Mounts") or []
    actual = {
        (m.get("Source"), m.get("Destination"))
        for m in inspected
        if m.get("Type") == "bind" and m.get("RW") is False
    }
    return (
        host.get("Runtime") == "runc"
        and host.get("Privileged") is False
        and host.get("ReadonlyRootfs") is True
        and host.get("IpcMode") == "private"
        and host.get("PidMode") in ("", "private")
        and host.get("CapDrop") == ["ALL"]
        and not any(
            host.get(k)
            for k in (
                "CapAdd",
                "Devices",
                "DeviceRequests",
                "DeviceCgroupRules",
                "VolumesFrom",
            )
        )
        and "no-new-privileges:true" in (host.get("SecurityOpt") or [])
        and config.get("User") == user
        and actual == mounts
        and len(inspected) == len(mounts)
    )


class _GuardedPauseClient:
    def __init__(self, client, user):
        self._client = client
        self._user = user
        self.containers = self

    def __getattr__(self, key):
        return getattr(self._client, key)

    def get(self, *args, **kwargs):
        return self._client.containers.get(*args, **kwargs)

    def create(self, **options):
        _reject_create_extras(options, frozenset())
        return self._client.containers.create(
            **_force_privilege_boundary(options, self._user)
        )


class ProtectedCPUDockerDeployer(DockerDeployer):
    """Control the final options and inspect this workload before any start."""

    def __init__(
        self, *, daemon_id, docker_root, mounts, uid, gid, image, pause_image, labels
    ):
        workload_docker_contract()
        if (
            not daemon_id
            or not docker_root
            or envs.GPUSTACK_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT is not False
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", image)
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", pause_image)
            or not labels
            or uid <= 0
            or gid <= 0
        ):
            raise CPUProfileRefused("private Docker verification required")
        super().__init__()
        if self._client is None:
            raise CPUProfileRefused("private Docker unavailable")
        info = self._client.info()
        if (
            info.get("ID") != daemon_id
            or info.get("DockerRootDir") != docker_root
            or info.get("DefaultRuntime") != "runc"
        ):
            raise CPUProfileRefused("unexpected private Docker daemon identity")
        self._user = f"{uid}:{gid}"
        self._mounts = frozenset(mounts)
        self._image = image
        self._pause_image = pause_image
        self._labels = dict(labels)
        self._pause_id = None

    def _prepare_mirrored_deployment(self):
        if envs.GPUSTACK_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT is not False:
            raise CPUProfileRefused("mirrored deployment not allowed")
        self._mutate_create_options = self._harden_run

    def _harden_run(self, options):
        _reject_create_extras(options, self._mounts)
        return _force_privilege_boundary(options, self._user)

    def _create_pause_container(self, workload):
        scoped = copy(self)
        scoped._client = _GuardedPauseClient(self._client, self._user)
        pause = DockerDeployer._create_pause_container(scoped, workload)
        self._pause_id = pause.id
        return pause

    def _start_containers(self, container, force=True):
        containers = container if isinstance(container, list) else [container]
        for item in containers:
            item.reload()
            is_pause = item.id == self._pause_id
            expected = frozenset() if is_pause else self._mounts
            expected_image = self._pause_image if is_pause else self._image
            labels = (item.attrs.get("Config") or {}).get("Labels") or {}
            if item.attrs.get("Image") != expected_image or any(
                labels.get(key) != value for key, value in self._labels.items()
            ):
                raise CPUProfileRefused("Docker workload identity changed before start")
            if item.status not in (
                "created",
                "running",
            ) or not _matches_live_inspection(
                item.attrs, user=self._user, mounts=expected
            ):
                raise CPUProfileRefused("Docker workload failed pre-start inspection")
            DockerDeployer._start_containers(item, force=force)
            if not is_pause:
                result = item.exec_run(
                    [
                        "/bin/sh",
                        "-ec",
                        "for n in /dev/nv* /dev/dri /dev/infiniband /dev/kfd "
                        "/dev/davinci* /dev/accel; do test ! -e \"$n\"; done; "
                        "grep -E '^CapEff:[[:space:]]*0+$' /proc/self/status",
                    ],
                )
                if result.exit_code != 0:
                    item.stop(timeout=2)
                    raise CPUProfileRefused("protected CPU process device check failed")
