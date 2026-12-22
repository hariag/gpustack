from __future__ import annotations

"""Internal policy for an explicitly enrolled CPU-only inference workload."""

from dataclasses import dataclass
from typing import Mapping
import re


class CPUProfileRefused(ValueError):
    """The active enrollment cannot satisfy the isolation contract."""


@dataclass(frozen=True)
class CPUEnrollment:
    """Trusted operator config. Never derive this from inference headers or env."""

    model_id: int
    cluster_id: int
    organization_id: int
    image_id: str


@dataclass(frozen=True)
class CPUSchedule:
    model_id: int
    cluster_id: int
    organization_id: int
    worker_id: int
    instance_id: int
    restart_count: int
    backend: str
    role: str | None
    workers: tuple[int, ...]
    requests_accelerator: bool
    requests_host_devices: bool


def check_cpu_schedule(
    enrollment: CPUEnrollment | None, placement: CPUSchedule
) -> bool:
    """Disabled profiles leave legacy unaffected; mismatches never fall back."""
    if enrollment is None:
        return False
    if not (
        (placement.model_id, placement.cluster_id, placement.organization_id)
        == (enrollment.model_id, enrollment.cluster_id, enrollment.organization_id)
        and min(placement.model_id, placement.cluster_id, placement.organization_id) > 0
        and placement.worker_id > 0
        and placement.instance_id > 0
        and placement.restart_count >= 0
        and placement.backend == "Custom"
        and placement.role is None
        and placement.workers == (placement.worker_id,)
        and placement.requests_accelerator is False
        and placement.requests_host_devices is False
        and re.fullmatch(r"sha256:[a-f0-9]{64}", enrollment.image_id)
    ):
        raise CPUProfileRefused("invalid CPU-only placement")
    return True


def cpu_execution_labels(
    enrollment: CPUEnrollment | None, placement: CPUSchedule
) -> dict[str, str]:
    if not check_cpu_schedule(enrollment, placement):
        return {}
    return {
        "gpustack.ai/model-instance-id": str(placement.instance_id),
        "gpustack.ai/worker-id": str(placement.worker_id),
        "gpustack.ai/restart-count": str(placement.restart_count),
        "gpustack.ai/cpu-inference-profile": "v1",
    }


def check_cpu_runtime(
    enrollment: CPUEnrollment, placement: CPUSchedule, inspection: Mapping
) -> bool:
    """Inspect actual local Docker runtime output, not a client claim.

    A positive result is necessary but not sufficient: the caller must check
    authenticated workload ownership, exact live executable ID/start time,
    actual device visibility, and hold a generation fence during execution.
    """
    labels = cpu_execution_labels(enrollment, placement)
    host = inspection.get("HostConfig")
    config = inspection.get("Config")
    actual_labels = config.get("Labels") if isinstance(config, Mapping) else None
    if not isinstance(host, Mapping) or not isinstance(actual_labels, Mapping):
        return False
    isolated = (
        host.get("Runtime") == "runc"
        and host.get("Privileged") is False
        and host.get("DeviceRequests") in (None, [])
        and host.get("Devices") in (None, [])
        and host.get("DeviceCgroupRules") in (None, [])
        and host.get("PidMode") in ("", "private")
        and host.get("IpcMode") in ("", "private")
    )
    return bool(
        isolated
        and inspection.get("Image") == enrollment.image_id
        and labels
        and all(actual_labels.get(key) == val for key, val in labels.items())
    )
