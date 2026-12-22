"""Protected factory uses the normal committed DTO and Docker SDK, no GPU access."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gpustack.native_prefill.operator_worker_factory import LocalModelApproval, OperatorWorkerFactory
from gpustack.schemas.model_revisions import PDExecutionConfig
from gpustack.schemas.models import DPRankPlacement, ModelInstanceWorkload, PortBand
from gpustack.schemas.pd_mode_resolution import PDImageArtifact
from gpustack.worker.worker import Worker

from test_operator_managed_group import _launch


def _case(tmp_path, mode, *, features=()):
    launch = _launch("prefill", 11)
    weight = tmp_path / "approved-weights"
    weight.mkdir(exist_ok=True)
    (weight / "config.json").write_text("{}")
    item = ModelInstanceWorkload(
        name="owned-native-workload", worker_id=launch.actor.worker_id, state="pending",
        dp_rank_placements=[DPRankPlacement(dp_rank=0, node_rank=0, gpu_indexes=[2], api_port=17888)],
    )
    row = SimpleNamespace(
        state="starting", id=launch.actor.instance_id, worker_id=launch.actor.worker_id,
        pid=launch.actor.pid, restart_count=launch.actor.restart_count,
        pd_revision_id=launch.revision_id, role=launch.role, port=17888,
        gpu_indexes=[2], resolved_path=str(weight),
        named_ports={"kv_side_channel": PortBand(base=17889, count=1)},
    )
    plan = PDExecutionConfig.model_validate({
        "revision":2, "spec":{}, "plan":{
            "mode":"vllm-nixl", "topology":"pd", "router":"vLLM Router",
            "vendor":"nvidia", "catalog_digest":"demo",
            "mode_spec":{"name":"vllm-nixl"}, "features":list(features),
            "roles":{launch.role:{"command_source":"image_entrypoint",
                                   "artifact":{"image_name":launch.facts.immutable_image,
                                               "operator_approval_digest":launch.facts.approval_digest}}},
        },
    })
    policy = {(launch.scope, launch.model_id, launch.role): LocalModelApproval(
        weight, launch.facts.approval_digest, 65534, 65534, "/usr/local/bin/vllm"
    )} if mode == "approved" else {}
    authority = SimpleNamespace(bind=Mock(return_value=launch), require_workload=Mock(),
                                revalidate=Mock())
    docker = SimpleNamespace(networks=object(), containers=object(), images=object())
    factory = OperatorWorkerFactory(authority, docker, local_profiles=policy)
    manager = SimpleNamespace(_clientset=SimpleNamespace(model_instances=SimpleNamespace(
        get_pd_execution_config=Mock(return_value=plan)
    )), _provisioning_processes={})
    return factory, manager, row, item, launch, plan


def test_plan_factory_trusted_scope_and_actual_sdk(tmp_path):
    factory, manager, row, item, launch, plan = _case(tmp_path, "approved")
    role = factory._component(row, item, plan, launch)
    assert not factory.dispatcher.claims(item.name)
    with pytest.raises(ValueError, match="not enrolled"):
        factory.prepare_registered(manager, row, item)
    assert role.policy.network_mode == "none"  # attached only in the verified runtime transaction
    assert role.create_options["entrypoint"] == ["/usr/local/bin/vllm"]
    assert "--trust-remote-code" not in role.create_options["command"]
    assert role.create_options["device_requests"][0]["DeviceIDs"] == [launch.uuid]
    assert role.create_options["mounts"][0]["ReadOnly"] is True
    assert role.create_options["mounts"][0]["Source"] == row.resolved_path
    transfer = json.loads(role.create_options["command"][-1])
    assert transfer["kv_role"] == "kv_producer" and transfer["kv_load_failure_policy"] == "fail"
    assert role.create_options["environment"]["VLLM_NIXL_SIDE_CHANNEL_PORT"] == "17889"


@pytest.mark.parametrize("failure", ["no-profile", "wrong-weights", "features", "ports", "caller-command"])
def test_factory_fails_closed(tmp_path, failure):
    factory, manager, row, item, launch, plan = _case(
        tmp_path, "blocked" if failure=="no-profile" else "approved",
        features=("kv_event_routing",) if failure=="features" else (),
    )
    if failure == "wrong-weights":
        row.resolved_path = str(Path(row.resolved_path).parent / "other")
    if failure == "ports":
        row.named_ports["kv_side_channel"].count = 2
    if failure == "caller-command":
        plan.plan.roles[row.role].command_source = "role"
    with pytest.raises(ValueError):
        factory._component(row, item, plan, launch)
    assert not factory.dispatcher.claims(item.name)


def test_worker_install_is_private_and_normal_plan_is_unchanged(tmp_path):
    factory, manager, row, item, launch, plan = _case(tmp_path, "approved")
    assert not hasattr(manager, "_operator_managed_factory")
    worker = SimpleNamespace(_serve_manager=manager)
    Worker.configure_protected_operator_factory(worker, factory)
    assert manager._protected_registered_publisher is factory.dispatcher
    with pytest.raises(ValueError):
        Worker.configure_protected_operator_factory(worker, factory)
    plan.plan.roles[row.role].artifact = PDImageArtifact(image_name=launch.facts.immutable_image)
    assert not factory.prepare_registered(manager, row, item)
    factory._authority.bind.assert_not_called()


def test_preparation_ticket_requires_real_local_child_identity(tmp_path, monkeypatch):
    from multiprocessing import Process
    from time import sleep

    from gpustack.native_prefill.operator_worker_factory import read_preparation_projection

    factory, manager, row, item, launch, execution = _case(tmp_path, "approved")
    row.state = "scheduled"
    row.draining_since = None
    row.gpu_type = "cuda"
    row.owner_principal_id = launch.scope.principal_id
    row.cluster_id = launch.scope.cluster_id
    row.model_id = launch.model_id
    row.group_id = launch.group_id
    row.spec_digest = launch.spec_digest
    row.distributed_servers = SimpleNamespace(
        orchestration_mode="managed", workloads=[], stop_requested=False, subordinate_workers=[]
    )
    manager._worker_id = launch.actor.worker_id
    client = manager._clientset
    client.model_instances.get = Mock(return_value=row)
    client.models = SimpleNamespace(get=Mock(return_value=object()))
    child = Process(target=sleep, args=(5,))
    child.start()
    try:
        ticket = factory.accept_preparation(manager, row)
        assert ticket is not None and ticket.instance_id == row.id
        monkeypatch.setattr("gpustack.worker.pd_execution.project_pd_execution_model",
                            lambda model, exec_config: (model, exec_config))
        assert read_preparation_projection(client, ticket)[1] is execution
        row.state = "initializing"
        row.pid = child.pid
        manager._provisioning_processes[row.id] = child
        assert read_preparation_projection(client, ticket, actor_pid=child.pid)[1] is execution
        assert factory.require_prepared_child(manager, ticket, row).pid == child.pid
        with pytest.raises(ValueError, match="another actor"):
            read_preparation_projection(client, ticket, actor_pid=child.pid + 1)
        row.restart_count += 1
        with pytest.raises(ValueError, match="does not match"):
            factory.require_prepared_child(manager, ticket, row)
        factory.forget_retired_preparation(instance_id=row.id, restart=row.restart_count)
        assert factory._preparing[row.id] == ticket
        factory.forget_retired_preparation(instance_id=row.id, restart=ticket.restart)
        assert row.id not in factory._preparing
    finally:
        child.terminate()
        child.join(timeout=5)


def test_registered_factory_never_skips_the_installed_preparation_fence(tmp_path):
    factory, manager, row, item, _, _ = _case(tmp_path, "approved")
    Worker.configure_protected_operator_factory(SimpleNamespace(_serve_manager=manager), factory)
    with pytest.raises(ValueError, match="no protected preparation ticket"):
        factory.prepare_registered(manager, row, item)
    factory._authority.bind.assert_not_called()
