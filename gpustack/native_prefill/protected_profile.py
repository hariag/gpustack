"""Daemon readback gate for a separately authorized, opt-in native role."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ProtectedProfile:
    image_id: str
    role_uid: int
    role_gid: int
    mounts: tuple[tuple[str, str, bool], ...]
    gpu_uuid: str | None = None
    network_mode: str = "none"

    def verify_created(self, attrs: dict, *, container_id: str) -> None:
        """Require the exact not-yet-started object; never call Docker start here."""
        config, host, state = (attrs.get(key) or {} for key in (
            "Config", "HostConfig", "State",
        ))
        actual_mounts = attrs.get("Mounts") or []
        mounts = {
            (m.get("Source"), m.get("Destination"), m.get("RW"))
            for m in actual_mounts if m.get("Type") == "bind"
        }
        device_requests = host.get("DeviceRequests") or []
        if self.gpu_uuid is None:
            valid_devices = not device_requests
        else:
            valid_devices = (
                re.fullmatch(r"GPU-[0-9a-fA-F-]{36}", self.gpu_uuid)
                and len(device_requests) == 1
                and device_requests[0].get("Driver") == "nvidia"
                and device_requests[0].get("DeviceIDs") == [self.gpu_uuid]
                and device_requests[0].get("Count") == 0
                and device_requests[0].get("Capabilities") == [["gpu"]]
                and not device_requests[0].get("Options")
            )
        options = set(host.get("SecurityOpt") or ())
        safe = (
            re.fullmatch(r"[0-9a-f]{64}", container_id)
            and attrs.get("Id") == container_id
            and state.get("Status") == "created"
            and state.get("Running") is False
            and re.fullmatch(r"sha256:[0-9a-f]{64}", self.image_id)
            and attrs.get("Image") == self.image_id
            and self.role_uid > 0 and self.role_gid > 0
            and config.get("User") == f"{self.role_uid}:{self.role_gid}"
            and host.get("Runtime") == "runc"
            and host.get("Privileged") is False
            and host.get("ReadonlyRootfs") is True
            and host.get("NetworkMode") == self.network_mode
            and host.get("IpcMode") in {"private", "none"}
            and host.get("PidMode") == ""
            and host.get("CgroupnsMode") == "private"
            and not host.get("VolumesFrom")
            and not host.get("Links")
            and host.get("UTSMode") == ""
            and not host.get("Devices")
            and not host.get("DeviceCgroupRules")
            and not host.get("PortBindings")
            and not host.get("PublishAllPorts")
            and not host.get("GroupAdd")
            and not host.get("CapAdd")
            and host.get("CapDrop") == ["ALL"]
            and options in ({"no-new-privileges"}, {"no-new-privileges:true"})
            and (host.get("RestartPolicy") or {}).get("Name") in {"", "no"}
            and len(actual_mounts) == len(mounts) == len(self.mounts)
            and mounts == set(self.mounts)
            and all(m.get("Propagation") in {"private", "rprivate"} for m in actual_mounts)
            and valid_devices
        )
        if not safe:
            raise ValueError("native role container failed protected create readback")
