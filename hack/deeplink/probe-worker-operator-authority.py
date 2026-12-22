"""Exercise genuine product DTOs; no GPU, network or injected allocator in the server."""
import json
from pathlib import Path
import runpy
from types import SimpleNamespace

from gpustack.native_prefill.operator_worker_authority import OperatorWorkerAuthority
from gpustack.schemas.model_revisions import PDExecutionConfig
from gpustack.schemas.models import ModelInstanceLaunchIdentity, ModelInstancePublic
from gpustack.schemas.workers import WorkerPublic
from gpustack.worker.pd_execution import read_model_for_instance
from gpustack.server.pd.operator_engine_facts import WORKER_CAPABILITY, worker_claim


context = runpy.run_path(str(Path(__file__).with_name("probe.py")))
facts, reply = context["resolve"](context["policy"], selected=SimpleNamespace(
    cluster_id=23, owner_principal_id=22,
    status=SimpleNamespace(
        kernel=context["kernel"], gpu_devices=[SimpleNamespace(type="cuda", vendor="NVIDIA")],
        pd_execution_features=[WORKER_CAPABILITY] + [
            worker_claim(fact.approval_digest) for fact in context["facts"]
        ],
    ),
))
assert len(facts) == 2
timestamp = "2026-12-22T00:00:00Z"
good = ModelInstancePublic.model_validate({
    "id": 187, "worker_id": 3, "model_id": 46, "owner_principal_id": 22,
    "cluster_id": 23, "group_id": "group-owned", "spec_digest": "spec-owned",
    "pd_revision_id": 9, "state": "starting", "role": "prefill",
    "pid": 101, "restart_count": 0, "gpu_type": "cuda", "gpu_indexes": [2],
    "name": "prefill-case", "model_name": "worker-case", "source": "local_path",
    "local_path": "/weights/qwen", "created_at": timestamp, "updated_at": timestamp,
})
worker = WorkerPublic.model_validate({
    "id": 3, "owner_principal_id": 22, "cluster_id": 23, "me": True,
    "name": "registered", "hostname": "registered", "ip": "127.0.0.1", "port": 55659,
    "ifname": "eth0", "created_at": timestamp, "updated_at": timestamp,
    "status": {
        "kernel": {"name": "Linux", "version": "6.18", "release": "6.18", "architecture": "x86_64"},
        "pd_execution_features": [WORKER_CAPABILITY, worker_claim(facts[0].approval_digest)],
        "gpu_devices": [{"index": 2, "vendor": "NVIDIA", "type": "cuda",
                         "name": "A10", "uuid": "GPU-97a3b21a-3cef-4f06-82a6-948b88ed55d2"}],
    },
})
config = PDExecutionConfig(revision=2, spec={}, plan=reply.plan)
actor = ModelInstanceLaunchIdentity.from_instance(good)

def deny(fn):
    try:
        fn()
    except (ValueError, OSError):
        return
    raise AssertionError("unsafe Worker launch was not denied")

case = SimpleNamespace(rows=[good, good], worker=worker, config=config, clock=10)

def current(*, id, use_cache, check_configuration):
    assert id == good.id and use_cache is False and check_configuration is True
    return case.rows.pop(0)

def current_worker(*, id, use_cache):
    assert id == good.worker_id and use_cache is False
    return case.worker

api = SimpleNamespace(
    model_instances=SimpleNamespace(
        get=current, get_pd_execution_config=lambda *, id: case.config
    ),
    workers=SimpleNamespace(get=current_worker),
)
# /tmp itself is not allowed by the operator loader. Create the policy on the
# reviewed root-owned private scratch mount mapped as /policy for this probe.
policy = Path("/policy/approval.json")
policy.write_text(json.dumps(context["raw"]))
policy.chmod(0o600)
pipeline = OperatorWorkerAuthority(policy, api, clock=lambda: case.clock)
def get():
    return pipeline.bind(instance_id=good.id, actor=actor)
pin = get()
assert pin.actor == actor and pin.revision == 2 and pin.revision_id == 9
assert pin.uuid == worker.status.gpu_devices[0].uuid
assert pin.facts.approval_digest == config.plan.roles["prefill"].artifact.operator_approval_digest

for bad_member in (
    good.model_copy(update={"restart_count": 2}),
    good.model_copy(update={"pid": 999}),
    good.model_copy(update={"owner_principal_id": 70}),
    good.model_copy(update={"gpu_indexes": [3]}),
    good.model_copy(update={"pd_revision_id": 12}),
    good.model_copy(update={"state": "stopping"}),
):
    case.rows = [good, bad_member]
    deny(get)

for bad_worker in (
    worker.model_copy(update={"me": False}),
    worker.model_copy(update={"owner_principal_id": 31}),
    worker.model_copy(update={"status": worker.status.model_copy(update={
        "pd_execution_features": [WORKER_CAPABILITY]
    })}),
):
    case.rows = [good, good]
    case.worker = bad_worker
    deny(get)
case.worker = worker
case.rows = [good, good]
case.config = config.model_copy(update={"revision": 4})
deny(lambda: pipeline.revalidate(pin))
case.config = config
case.clock = 90
case.rows = [good, good]
deny(get)
case.clock = 10
case.rows = [good, good]
policy.chmod(0o662)
deny(get)
policy.chmod(0o600)
policy.unlink()
deny(get)
deny(lambda: OperatorWorkerAuthority(None, api).bind(instance_id=good.id, actor=actor))

api.models = SimpleNamespace(get=lambda **_kwargs: object())
case.clock = 10
# Stock role projection cannot consume marked artifacts even with a valid plan.
deny(lambda: read_model_for_instance(api, good))
print("OPERATOR_TYPED_BINDING_ACTIVE_AND_DENY_MATRIX_NO_MODEL_DEVICE")
