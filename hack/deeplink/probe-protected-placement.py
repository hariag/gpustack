"""Typed product placement/SDK rendering probe; never opens Docker or GPUs."""
from types import SimpleNamespace

import docker

from gpustack.native_prefill.protected_placement import (
    ApprovedLaunch,
    approved_component,
    select_assigned_uuid,
    resolve_assigned_uuid,
)
from gpustack.native_prefill.protected_profile import ProtectedProfile
from gpustack.schemas.models import ModelInstancePublic, ModelInstanceLaunchIdentity
from gpustack.schemas.workers import GPUDeviceInfo, WorkerPublic

uuid = "GPU-01234567-0123-0123-0123-0123456789ab"
placement = ModelInstanceLaunchIdentity(instance_id=8, worker_id=9, pid=10, restart_count=2)
expected = ApprovedLaunch(placement, 1, 2, "group", "spec", "prefill", uuid)
instance = ModelInstancePublic.model_construct(
    id=8, worker_id=9, pid=10, restart_count=2, owner_principal_id=1, model_id=2,
    group_id="group", spec_digest="spec", role="prefill", pd_revision_id=7, state="starting",
    draining_since=None, distributed_servers=None, gpu_type="cuda", gpu_indexes=[3],
)
dev = GPUDeviceInfo(index=3, vendor="nvidia", type="cuda", uuid=uuid)
worker = WorkerPublic.model_construct(id=9, status=SimpleNamespace(gpu_devices=[dev]))
assert select_assigned_uuid(expected, instance, worker) == uuid
for changed in (
    {"restart_count": 3}, {"worker_id": 12}, {"model_id": 50},
    {"owner_principal_id": 6}, {"spec_digest": "other"},
    {"role": "decode"}, {"gpu_indexes": [3, 4]}, {"gpu_type": "rocm"},
):
    try:
        select_assigned_uuid(expected, instance.model_copy(update=changed), worker)
    except ValueError:
        pass
    else:
        raise AssertionError(changed)
for devices in ([], [dev, dev], [dev.model_copy(update={"uuid": "another"})]):
    peer = worker.model_copy(update={"status": SimpleNamespace(gpu_devices=devices)})
    try:
        select_assigned_uuid(expected, instance, peer)
    except ValueError:
        pass
    else:
        raise AssertionError(devices)
image = "sha256:" + "a" * 64
row = approved_component("approved", "run", ProtectedProfile(image, 1000, 1000, (), uuid),
                         entrypoint=("/bin/true",), command=())
gpu = row.create_options["device_requests"][0]
assert gpu["DeviceIDs"] == [uuid] and gpu["Count"] == 0 and gpu["Capabilities"] == [["gpu"]]
for phase in ("pause", "init", "restart"):
    helper = approved_component("approved", phase, ProtectedProfile(image, 1000, 1000, ()),
                                entrypoint=("/bin/true",), command=())
    assert "device_requests" not in helper.create_options
    assert helper.create_options["environment"]["NVIDIA_VISIBLE_DEVICES"] == "void"
print(f"real schemas and Docker SDK {docker.__version__}: one exact UUID; eleven placement controls; helpers no devices")

def instance_get(**kwargs):
    assert kwargs == {"id": 8, "use_cache": False, "check_configuration": True}
    return instance

def worker_get(**kwargs):
    assert kwargs == {"id": 9, "use_cache": False}
    return worker

def guarded_pd(member):
    assert member == 8
    return SimpleNamespace(plan=SimpleNamespace(roles={"prefill": object()}))

scoped_client = SimpleNamespace(
    model_instances=SimpleNamespace(get=instance_get, get_pd_execution_config=guarded_pd),
    workers=SimpleNamespace(get=worker_get),
)
assert resolve_assigned_uuid(scoped_client, expected) == uuid
scoped_client.model_instances.get_pd_execution_config = lambda _: None
try:
    resolve_assigned_uuid(scoped_client, expected)
except ValueError:
    pass
else:
    raise AssertionError("missing authoritative config allowed launch")
print("no-cache placement and assigned PD guard: selected or explicitly denied")
