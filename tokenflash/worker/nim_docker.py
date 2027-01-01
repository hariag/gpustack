"""Expose only the assigned NVIDIA GPUs to NIM's container-level discovery."""

import re
from typing import List, Optional

from docker.types import DeviceRequest
from tokenflash_runtime.deployer.docker import DockerDeployer

from tokenflash.schemas.workers import GPUDeviceStatus


def _device_id(card: GPUDeviceStatus) -> str:
    # UUIDs survive different GPU numbering on the host and in the Worker.
    identifier = getattr(card, "uuid", None)
    if not identifier:
        return str(card.index)
    if not re.fullmatch(
        r"GPU-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", identifier, re.I
    ):
        raise ValueError("NIM requires a physical CUDA device UUID")
    return identifier


class _NimDockerDeployer(DockerDeployer):
    def __init__(self, device_ids: List[str]):
        super().__init__()
        self._device_ids = device_ids
        self.visibility = {
            "NVIDIA_VISIBLE_DEVICES": ",".join(device_ids),
            "CUDA_VISIBLE_DEVICES": ",".join(map(str, range(len(device_ids)))),
        }

    def _prepare_mirrored_deployment(self):
        # The runtime appends the Worker's --gpus all *after* converting the
        # resource plan. Narrow only this instance's final RUN configuration,
        # before the runtime hashes it for reuse.
        super()._prepare_mirrored_deployment()
        mirror = self._mutate_create_options
        if not callable(mirror):
            raise RuntimeError("NIM needs Docker workload option isolation")

        def restrict(options):
            options = mirror(options)
            options["privileged"] = False
            options["devices"] = []
            options["device_requests"] = [
                DeviceRequest(
                    driver="nvidia",
                    count=0,
                    device_ids=self._device_ids,
                    capabilities=[["gpu"]],
                )
            ]
            options.setdefault("environment", {}).update(self.visibility)
            return options

        self._mutate_create_options = restrict


def nim_docker_deployer(
    assigned: Optional[List[int]], devices: List[GPUDeviceStatus]
) -> Optional[_NimDockerDeployer]:
    """Match the runtime's Docker-first selection without altering global state."""
    if not DockerDeployer.is_supported():
        return None
    if (
        not assigned
        or any(not isinstance(i, int) or i < 0 for i in assigned)
        or len(set(assigned)) != len(assigned)
        or len(devices) != len(assigned)
        or any(card.type != "cuda" for card in devices)
        or {card.index for card in devices} != set(assigned)
    ):
        raise ValueError("NIM needs a complete, non-empty CUDA GPU assignment")
    ids = [_device_id(card) for card in sorted(devices, key=lambda card: card.index)]
    if len(set(ids)) != len(ids):
        raise ValueError("NIM requires distinct CUDA GPU identities")
    return _NimDockerDeployer(ids)
