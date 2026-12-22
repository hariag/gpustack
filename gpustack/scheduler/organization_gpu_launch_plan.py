"""Immutable launch intent for the organization GPU quota review.

Not mounted in the scheduler or Worker; the stock runtime must not consume it
until storage, authentication and pre-start gates are wired together.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from gpustack.server.organization_gpu_footprint import MAX_BYTES


@dataclass(frozen=True, order=True)
class RuntimeGPU:
    worker_id: int
    worker_epoch: str
    device_uuid: str
    reserved_bytes: int


@dataclass(frozen=True, order=True)
class RuntimeMember:
    instance_id: int
    allocation_generation: int
    restart_count: int
    model_incarnation: str
    role: str
    primary_worker_id: int
    devices: tuple[RuntimeGPU, ...]


@dataclass(frozen=True)
class RuntimePlacement:
    organization_id: int
    cluster_id: int
    model_id: int
    lease_id: str
    members: tuple[RuntimeMember, ...]
    total_bytes: int


@dataclass(frozen=True)
class RequestedStart:
    instance_id: int
    allocation_generation: int
    restart_count: int
    model_incarnation: str


def _indexes(members: Iterable[RuntimeMember]):
    result = {}
    for member in members:
        if (
            member.instance_id <= 0 or member.instance_id in result
            or member.allocation_generation <= 0 or member.restart_count < 0
            or member.primary_worker_id <= 0 or not member.model_incarnation
            or not member.devices
        ):
            raise ValueError("Incomplete or ambiguous launch member")
        devices = set()
        for gpu in member.devices:
            key = (gpu.worker_id, gpu.device_uuid)
            if (
                gpu.worker_id <= 0 or not gpu.worker_epoch or not gpu.device_uuid
                or key in devices or type(gpu.reserved_bytes) is not int
                or not 0 < gpu.reserved_bytes <= MAX_BYTES
            ):
                raise ValueError("Incomplete or ambiguous launch device")
            devices.add(key)
        if member.primary_worker_id not in {device.worker_id for device in member.devices}:
            raise ValueError("Missing primary Worker footprint")
        result[member.instance_id] = member
    return result


def _shape(placement: RuntimePlacement):
    if (
        placement.organization_id <= 0 or placement.cluster_id <= 0
        or placement.model_id <= 0 or not placement.lease_id or not placement.members
    ):
        raise ValueError("Missing launch allocation scope")
    members = _indexes(placement.members)
    counted = sum(
        gpu.reserved_bytes for member in members.values() for gpu in member.devices
    )
    if type(placement.total_bytes) is not int or not 0 < counted <= MAX_BYTES:
        raise ValueError("Invalid launch byte total")
    if counted != placement.total_bytes:
        raise ValueError("Launch byte total does not match its device inventory")
    identity = (
        placement.organization_id, placement.cluster_id, placement.model_id,
        placement.lease_id, placement.total_bytes,
    )
    return identity, members


def _member_key(members):
    return {
        identity: (
            member.allocation_generation, member.restart_count, member.model_incarnation,
            member.role, member.primary_worker_id, frozenset(member.devices),
        )
        for identity, member in members.items()
    }


def verify_committed_gpu_launch(
    *, sealed: RuntimePlacement | None, current: RuntimePlacement,
    request: RequestedStart, worker_id: int, worker_epoch: str,
) -> tuple[RuntimeGPU, ...]:
    """Confirm only exact committed identity using server-reloaded cohort/footprint.

    The sealed snapshot may only come from a future atomic Scheduler
    transaction and the caller must have authenticated and revalidated the
    Worker epoch on the Server. A request body cannot supply either snapshot
    or worker identity. Returning a footprint does not start or release work.
    """
    if sealed is None or not worker_epoch:
        raise ValueError("Protected launch has no sealed committed plan or Worker epoch")
    expected_cohort, expected = _shape(sealed)
    cohort, actual = _shape(current)
    if expected_cohort != cohort or _member_key(expected) != _member_key(actual):
        raise ValueError("Committed launch plan or full cohort has changed")
    member = actual.get(request.instance_id)
    if member is None or (
        member.allocation_generation, member.restart_count, member.model_incarnation
    ) != (request.allocation_generation, request.restart_count, request.model_incarnation):
        raise ValueError("Request is for a stale or foreign launch generation")
    devices = tuple(gpu for gpu in member.devices if gpu.worker_id == worker_id)
    if not devices or any(gpu.worker_epoch != worker_epoch for gpu in devices):
        raise ValueError("Worker does not hold the reserved device epoch for this launch")
    return tuple(sorted(devices))
