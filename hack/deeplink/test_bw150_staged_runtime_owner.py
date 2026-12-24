"""Concrete staged owner keeps real workload and Sidecar authority together."""

from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from gpustack_runtime.deployer.docker import DockerWorkloadPlan

from gpustack.schemas.deeplink_staged_host import (
    BW150StagedRolePair,
    BW150StagedScheduledPair,
)
from gpustack.schemas.models import ModelInstanceStateEnum as State
from gpustack.server.pd.deeplink_artifacts import profile_digest
from gpustack.worker import deeplink_staged_runtime as runtime
from gpustack.worker.deeplink_bw150_identity import bw150_attempt_label
from gpustack.worker.backends.deeplink_bw150_staged import staged_input_tree_digest
from hack.deeplink.test_bw150_cdi_worker_lifecycle import setup
from hack.deeplink.test_bw150_role_start import data
from hack.deeplink.test_bw150_staged_cdi_runtime import fixture
from hack.deeplink.test_bw150_staged_review_contract import staged_fixture


def owner_fixture(monkeypatch, tmp_path):
    start, kwargs = fixture(tmp_path, monkeypatch)
    _, profile, _, _, _ = staged_fixture(tmp_path)
    inputs = kwargs["inputs"].model_copy(
        update={"profile_digest": profile_digest(profile)}
    )
    artifact = start.role_binding.artifact.model_copy(
        update={
            "profile_digest": inputs.profile_digest,
            "input_tree_digest": staged_input_tree_digest(inputs),
        }
    )
    start = start.model_copy(
        update={
            "role_binding": start.role_binding.model_copy(update={"artifact": artifact})
        }
    )
    model, row, manager, api, *_ = setup(monkeypatch)
    model.disaggregation.deeplink_staged_profile = profile
    model.disaggregation.mode = "custom"
    row.state = State.STARTING
    row.port, row.ports, row.named_ports = 30000, [30000], None
    row.resolved_path = start.resolved_model_path
    # Local test identity from the real Worker fixture.
    start = start.model_copy(update={"model_instance_id": row.id})
    dirs = [tmp_path / s for s in ("src_control", "sink_control", "sink_stage")]
    import os

    for directory in dirs:
        directory.mkdir(mode=0o700)
        if directory.stat().st_uid != kwargs["runtime_uid"]:
            os.chown(directory, kwargs["runtime_uid"], kwargs["runtime_gid"])
    material = runtime.StagedWorkerMaterial(
        inputs=inputs,
        model_id=start.model_id,
        revision_id=start.revision_id,
        execution_id=start.execution_id,
        worker_id=start.role_binding.worker_id,
        worker_uuid=start.role_binding.worker_uuid,
        worker_generation=start.role_binding.server_generation,
        prefill=runtime.StagedRoleScope(row.id, 2, str(dirs[0]), kwargs["stage_dir"]),
        decode=runtime.StagedRoleScope(row.id + 1, 2, str(dirs[1]), str(dirs[2])),
        runtime_uid=kwargs["runtime_uid"],
        runtime_gid=kwargs["runtime_gid"],
        render_gid=kwargs["render_gid"],
    )
    _, _, _, native = data("prefill")
    peer = start.role_binding.model_copy(
        update={"role": "decode", "device": native.decode.device}
    )
    proof = BW150StagedScheduledPair(
        model_id=start.model_id,
        revision_id=start.revision_id,
        execution_id=start.execution_id,
        prefill_instance_id=row.id,
        decode_instance_id=row.id + 1,
        pair=BW150StagedRolePair(prefill=start.role_binding, decode=peer),
    )
    api.get_staged_bw150_active_proof_v1 = Mock(return_value=proof)
    driver = NS(
        is_supported=Mock(return_value=True),
        _client=NS(
            images=NS(
                get=Mock(
                    return_value=NS(
                        id=kwargs["image_id"], labels=kwargs["image_labels"]
                    )
                )
            )
        ),
    )
    monkeypatch.setattr(runtime, "DockerDeployer", lambda: driver)
    monkeypatch.setattr(
        runtime,
        "_configured_hygon_cdi",
        Mock(return_value=kwargs["configured_cdi_devices"]),
    )
    monkeypatch.setenv(runtime.SPEC_ENV, "/test/reviewed-cdi.yaml")
    monkeypatch.setattr(runtime.runtime_envs, "GPUSTACK_RUNTIME_DEPLOY", "docker")
    monkeypatch.setattr(
        runtime,
        "transform_workload_plan",
        lambda config, plan: DockerWorkloadPlan(**plan.__dict__),
    )
    workloads = {}
    create = Mock(
        side_effect=lambda plan: workloads.update(
            {plan.name: NS(name=plan.name, labels=plan.labels)}
        )
    )
    remove = Mock(side_effect=lambda name: workloads.pop(name, None))
    monkeypatch.setattr(runtime, "get_workload", workloads.get)
    monkeypatch.setattr(runtime, "create_workload", create)
    monkeypatch.setattr(runtime, "delete_workload", remove)
    close = Mock(return_value=[])
    factory = Mock(return_value=NS(close=close))
    healthy = Mock(return_value=True)
    drained = Mock(return_value=True)
    monkeypatch.setattr(runtime.socket, "if_nameindex", lambda: [(1, "lo")])
    owner = runtime.install_isolated_staged_owner(
        manager,
        material,
        worker_ip="127.0.0.1",
        embedded=False,
        sidecar_factory=factory,
        healthy=healthy,
        drained=drained,
    )
    return (
        model,
        row,
        manager,
        api,
        start,
        material,
        owner,
        workloads,
        create,
        remove,
        factory,
        healthy,
        close,
    )


def test_real_owner_start_revalidate_active_sidecar_and_drain(monkeypatch, tmp_path):
    (
        model,
        row,
        manager,
        api,
        start,
        _,
        owner,
        workloads,
        create,
        remove,
        factory,
        _,
        close,
    ) = owner_fixture(monkeypatch, tmp_path)
    assert owner.accepts(row, model)
    metadata = row.get_deployment_metadata(manager._worker_id)
    authority = Mock(return_value=True)
    owner.start(manager, row, start, metadata, still_starting=authority)
    create.assert_called_once()
    assert authority.call_count == 2
    manager._start_container_log_persistence.assert_called_once_with(row)
    owner.start(manager, row, start, metadata, still_starting=authority)
    create.assert_called_once()
    plan = create.call_args.args[0]
    assert plan.name == metadata.name and plan.labels[
        runtime.OWNER_LABEL
    ] == bw150_attempt_label(row.id, 7, "exec-1", 2)
    with pytest.raises(ValueError, match="RUNNING"):
        owner.sidecar_for_running_attempt(row.id, 2)
    api.get.return_value = row.model_copy(update={"state": State.RUNNING})
    sidecar = owner.sidecar_for_running_attempt(row.id, 2)
    assert sidecar is owner.sidecar_for_running_attempt(row.id, 2)
    factory.assert_called_once()
    context = factory.call_args.args[0]
    assert context.current() == start
    api.get_staged_bw150_active_proof_v1.assert_called_with(row.id, 2, 30000)
    close.side_effect = [["pending"], ["pending"], [], []]
    assert owner.stop(row.id, 2) is False
    remove.assert_called_once_with(metadata.name)
    assert owner.role_stopped(row.id, 2)
    assert context.current() is None
    assert owner.stop(row.id, 2) is True
    assert owner.stop(row.id, 2) is None
    assert workloads == {}


@pytest.mark.parametrize(
    "case", ["stale", "occupied", "wrong-start", "wrong-generation", "transformed"]
)
def test_staged_owner_never_creates_outside_verified_scope(monkeypatch, tmp_path, case):
    _, row, manager, _, start, _, owner, workloads, create, _, _, _, _ = owner_fixture(
        monkeypatch, tmp_path
    )
    metadata = row.get_deployment_metadata(manager._worker_id)
    authority = Mock(return_value=True)
    if case == "stale":
        authority.return_value = False
        owner.start(manager, row, start, metadata, still_starting=authority)
    else:
        if case == "occupied":
            workloads[metadata.name] = NS(name=metadata.name, labels={})
        elif case == "wrong-start":
            start = start.model_copy(update={"restart_count": 9})
        elif case == "wrong-generation":
            from uuid import uuid4

            start = start.model_copy(
                update={
                    "role_binding": start.role_binding.model_copy(
                        update={"server_generation": uuid4()}
                    )
                }
            )
        elif case == "transformed":
            monkeypatch.setattr(
                runtime,
                "transform_workload_plan",
                lambda cfg, plan: DockerWorkloadPlan(
                    **(plan.__dict__ | {"host_network": False})
                ),
            )
        with pytest.raises(ValueError):
            owner.start(manager, row, start, metadata, still_starting=authority)
    create.assert_not_called()


@pytest.mark.parametrize(
    "case", ["unhealthy", "new-attempt", "bad-proof", "foreign-workload"]
)
def test_staged_sidecar_requires_fresh_owned_status(monkeypatch, tmp_path, case):
    _, row, manager, api, start, _, owner, workloads, _, remove, factory, healthy, _ = (
        owner_fixture(monkeypatch, tmp_path)
    )
    metadata = row.get_deployment_metadata(manager._worker_id)
    owner.start(manager, row, start, metadata, still_starting=lambda: True)
    api.get.return_value = row.model_copy(update={"state": State.RUNNING})
    if case == "unhealthy":
        healthy.return_value = False
    elif case == "new-attempt":
        api.get.return_value = row.model_copy(
            update={"state": State.RUNNING, "restart_count": 3}
        )
    elif case == "bad-proof":
        proof = api.get_staged_bw150_active_proof_v1.return_value
        api.get_staged_bw150_active_proof_v1.return_value = proof.model_copy(
            update={"execution_id": "wrong"}
        )
    elif case == "foreign-workload":
        workloads[metadata.name] = NS(name=metadata.name, labels={})
    with pytest.raises(ValueError):
        owner.sidecar_for_running_attempt(row.id, 2)
    factory.assert_not_called()
    if case == "foreign-workload":
        assert owner.stop(row.id, 2) is False
        remove.assert_not_called()


def test_install_rejects_external_namespace_and_repeated_owner(monkeypatch, tmp_path):
    _, _, manager, _, _, material, _, _, _, _, factory, healthy, _ = owner_fixture(
        monkeypatch, tmp_path
    )
    with pytest.raises(ValueError):
        runtime.install_isolated_staged_owner(
            manager,
            material,
            worker_ip="127.0.0.1",
            embedded=False,
            sidecar_factory=factory,
            healthy=healthy,
            drained=lambda *a: True,
        )
    manager._staged_bw150_runtime = None
    monkeypatch.setattr(
        runtime.socket, "if_nameindex", lambda: [(1, "lo"), (2, "eth0")]
    )
    with pytest.raises(ValueError):
        runtime.install_isolated_staged_owner(
            manager,
            material,
            worker_ip="127.0.0.1",
            embedded=False,
            sidecar_factory=factory,
            healthy=healthy,
            drained=lambda *a: True,
        )
