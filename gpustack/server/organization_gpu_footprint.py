"""Validate byte footprints before any opted-in placement is persisted.

Inputs must be resolved by the locked scheduler, not a request body. This
module neither queries inventory nor establishes a Worker identity.
"""

from __future__ import annotations

from dataclasses import dataclass

MAX_BYTES = (1 << 63) - 1


@dataclass(frozen=True)
class DeviceClaim:
    worker_id: int
    worker_generation: str
    device_address: str
    reserved_bytes: int
    capacity_bytes: int


@dataclass(frozen=True)
class PlacementMember:
    instance_id: int
    generation: int
    claims: tuple[DeviceClaim, ...]
    established_cpu_only: bool
    overcommits: bool
    unmanaged_cache: bool


def _positive(value: int) -> bool:
    return type(value) is int and 0 < value <= MAX_BYTES


def validated_footprint_bytes(
    expected_members: frozenset[int], members: tuple[PlacementMember, ...]
) -> int:
    """Return exact reserved bytes for a complete locked placement cohort."""
    if not expected_members or {m.instance_id for m in members} != expected_members:
        raise ValueError("Incomplete placement footprint")
    if len(members) != len(expected_members):
        raise ValueError("Duplicate placement member")
    total = 0
    devices: dict[tuple[int, str], tuple[str, int, int]] = {}
    for member in members:
        if not _positive(member.instance_id) or not _positive(member.generation):
            raise ValueError("Invalid placement generation")
        if member.overcommits or member.unmanaged_cache:
            raise ValueError("Unmanaged resources in placement")
        if bool(member.claims) == member.established_cpu_only:
            raise ValueError("Ambiguous placement resource claim")
        member_devices = set()
        for claim in member.claims:
            if (
                not _positive(claim.worker_id)
                or not claim.worker_generation
                or not claim.device_address
                or not _positive(claim.capacity_bytes)
                or not _positive(claim.reserved_bytes)
            ):
                raise ValueError("Unknown Worker or device footprint")
            address = (claim.worker_id, claim.device_address)
            if address in member_devices:
                raise ValueError("Duplicate device in placement member")
            member_devices.add(address)
            generation, capacity, reserved = devices.get(
                address, (claim.worker_generation, claim.capacity_bytes, 0)
            )
            if generation != claim.worker_generation or capacity != claim.capacity_bytes:
                raise ValueError("Conflicting locked device inventory")
            reserved += claim.reserved_bytes
            if reserved > capacity:
                raise ValueError("Physical placement exceeds device capacity")
            devices[address] = (generation, capacity, reserved)
            total += claim.reserved_bytes
            if total > MAX_BYTES:
                raise ValueError("Placement footprint exceeds the ledger range")
    return total
