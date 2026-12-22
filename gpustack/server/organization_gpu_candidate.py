"""Read opted-in claims against inventory obtained under scheduler Worker locks."""

from gpustack.server.organization_gpu_footprint import DeviceClaim


def locked_device_claims(selected, worker, worker_generation, *, gpu_type=None):
    """Resolve selected indices to stable device UUIDs on the locked Worker row.

    Worker process generation is a separate authenticated lifecycle input.
    A Worker inventory UUID, address, or last heartbeat is not a substitute.
    """
    reservation = selected.computed_resource_claim
    vram = reservation.vram if reservation else None
    indexes = tuple(selected.gpu_indexes or ())
    if (
        not indexes
        or len(indexes) != len(set(indexes))
        or set(vram or ()) != set(indexes)
    ):
        raise ValueError("GPU indices and VRAM claim must match exactly")
    if not worker_generation or reservation.is_unified_memory is not False:
        raise ValueError("Placement has no verified generation or discrete memory")
    if not gpu_type:
        raise ValueError("Placement has no GPU backend type")
    status = worker.status
    inventory = {}
    seen_uuids = set()
    for device in status.gpu_devices or () if status else ():
        if device.type != gpu_type or device.index not in indexes:
            continue
        memory = device.memory
        if (
            not device.uuid
            or not memory
            or memory.is_unified_memory is not False
            or device.index in inventory
            or device.uuid in seen_uuids
        ):
            raise ValueError("Missing or ambiguous locked GPU inventory")
        inventory[device.index] = (device.uuid, memory.total)
        seen_uuids.add(device.uuid)
    if set(inventory) != set(indexes):
        raise ValueError("GPU placement is missing locked device inventory")
    return tuple(
        DeviceClaim(worker.id, worker_generation, inventory[i][0], vram[i], inventory[i][1])
        for i in sorted(indexes)
    )
