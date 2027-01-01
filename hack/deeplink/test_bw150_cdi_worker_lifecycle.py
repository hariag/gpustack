from datetime import datetime, timedelta, timezone
from threading import Lock
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from gpustack_runtime.deployer import WorkloadPlan

from gpustack.schemas.deeplink_local_launch import (
    BW150RolePreparationV1,
    BW150RoleStartV1,
)
from gpustack.schemas.models import (
    ComputedResourceClaim,
    ModelInstance,
    ModelInstanceStateEnum as State,
)
from gpustack.worker import deeplink_bw150_worker as native
from gpustack.worker import serve_manager
from hack.deeplink.test_bw150_role_start import data, set_ports
from gpustack.server.pd.deeplink_role_start import resolve_native_bw150_role_start


def setup(monkeypatch):
    model, row, peer, pair = data("prefill")
    row.restart_count = 2
    row.computed_resource_claim = ComputedResourceClaim(
        vram=row.computed_resource_claim.vram
    )
    row.name = "adapter-instance-123"
    row.model_name = "demo-model"
    row.worker_ip = "127.0.0.1"
    row.source = "huggingface"
    row.huggingface_repo_id = "Qwen/Qwen3-0.6B"
    row.resolved_path = "/models/reviewed"
    start = BW150RoleStartV1(
        inputs=resolve_native_bw150_role_start(model, row, peer, pair, role="prefill"),
        restart_count=2,
        resolved_model_path=row.resolved_path,
    )
    row = ModelInstance(**vars(row))
    api = NS(
        get=Mock(return_value=row),
        prepare_native_bw150_v1=Mock(
            return_value=BW150RolePreparationV1(
                model_id=row.model_id,
                model_instance_id=row.id,
                revision_id=row.pd_revision_id,
                execution_id="exec-1",
                restart_count=2,
                role="prefill",
            )
        ),
        read_native_bw150_start_v1=Mock(return_value=start),
    )
    mgr = NS(
        _worker_id=row.worker_id,
        _clientset=NS(model_instances=api),
        _starting_model_instances=set(),
        _model_instance_start_lock=Lock(),
        _assign_ports=Mock(side_effect=lambda mi, *_: set_ports(mi, 30000)),
        _report_model_instance=Mock(),
        _start_container_log_persistence=Mock(),
        _handle_model_instance_launch_failure=Mock(),
        _config=NS(),
    )
    plan = Mock(
        side_effect=lambda start, metadata, *rest: WorkloadPlan(name=metadata.name)
    )
    created = {}
    launch = Mock(side_effect=lambda p: created.setdefault(p.name, NS(labels=p.labels)))
    monkeypatch.setattr(native, "_local_plan", plan)
    monkeypatch.setattr(native, "get_workload", created.get)
    from gpustack.worker import deeplink_staged_worker

    monkeypatch.setattr(deeplink_staged_worker, "get_workload", created.get)
    monkeypatch.setattr(native, "create_workload", launch)
    monkeypatch.setattr(native, "transform_workload_plan", lambda _, p: p)
    return model, row, mgr, api, plan, launch, created


def test_prepare_then_real_start_uses_normal_identity_and_is_idempotent(monkeypatch):
    model, row, mgr, api, plan, launch, created = setup(monkeypatch)
    mgr._handle_model_instance_launch_failure.side_effect = lambda mi, exc: pytest.fail(
        repr(exc)
    )
    row.state = State.SCHEDULED
    row.port = None
    row.ports = []
    row.named_ports = None
    row.resolved_path = None
    native.advance_native_bw150_lifecycle(mgr, row, model)
    api.prepare_native_bw150_v1.assert_called_once_with(row.id, 2)
    mgr._assign_ports.assert_called_once()
    fields = mgr._report_model_instance.call_args.kwargs
    assert fields["state"] == State.INITIALIZING and fields["fence_assignment"]
    assert fields["ports"] == [30000, 30001, 30002, 30003]
    row.state = State.INITIALIZING
    native.advance_native_bw150_lifecycle(mgr, row, model)
    launch.assert_not_called()
    row.state = State.STARTING
    set_ports(row, 30000)
    row.resolved_path = "/models/reviewed"
    native.advance_native_bw150_lifecycle(mgr, row, model)
    native.advance_native_bw150_lifecycle(mgr, row, model)
    assert api.read_native_bw150_start_v1.call_count == 3
    launch.assert_called_once()
    assert (
        plan.call_args.args[1].name == row.get_deployment_metadata(row.worker_id).name
    )
    assert row.name in created
    from gpustack.worker.deeplink_bw150_identity import bw150_attempt_label
    from gpustack_runtime.deployer.__types__ import validate_label_value

    label = created[row.name].labels[native.OWNER_LABEL]
    assert label == bw150_attempt_label(row.id, row.pd_revision_id, "exec-1", 2)
    validate_label_value(label)

    mgr._start_container_log_persistence.assert_called_once()
    # Exercise the real existing stop method against the exact same name.
    mgr._model_instance_by_instance_id = {row.id: row}
    mgr._stop_container_log_persistence = Mock()
    mgr._is_provisioning = Mock(return_value=False)
    mgr._forget_stopped_model_instance = Mock()
    delete = Mock(side_effect=created.pop)
    monkeypatch.setattr(serve_manager, "delete_workload", delete)
    serve_manager.ServeManager._stop_assigned_model_instance.__wrapped__(
        mgr, row, clear_restart_backoff=True, delete_logs=False
    )
    delete.assert_called_once_with(row.name)
    assert not created and not mgr._starting_model_instances


@pytest.mark.parametrize("case", ["older-event", "other-workload", "create-failure"])
def test_does_not_recreate_or_lose_current_failure(monkeypatch, case):
    model, row, mgr, api, _, launch, created = setup(monkeypatch)
    observed = row.model_copy(deep=True)
    if case == "older-event":
        observed.restart_count -= 1
    elif case == "other-workload":
        created[row.name] = NS(labels={"unrelated": "true"})
    elif case == "create-failure":
        launch.side_effect = OSError("test create error")
    native.advance_native_bw150_lifecycle(mgr, observed, model)
    if case == "create-failure":
        launch.assert_called_once()
    else:
        launch.assert_not_called()
    assert mgr._handle_model_instance_launch_failure.call_count == (
        case != "older-event"
    )
    assert not mgr._starting_model_instances


def test_same_generation_heartbeat_refresh_does_not_cancel_start(monkeypatch):
    model, row, mgr, api, _, launch, _ = setup(monkeypatch)
    start = api.read_native_bw150_start_v1.return_value
    binding = start.inputs.role_binding
    renewed = binding.model_copy(
        update={
            "received_at": binding.received_at + timedelta(seconds=1),
            "server_sequence": binding.server_sequence + 1,
        }
    )
    second = start.model_copy(
        update={"inputs": start.inputs.model_copy(update={"role_binding": renewed})}
    )
    api.read_native_bw150_start_v1.side_effect = [start, second]
    native.advance_native_bw150_lifecycle(mgr, row, model)
    launch.assert_called_once()


def test_default_does_not_read_or_launch_native_profile(monkeypatch):
    monkeypatch.delenv(native.SPEC_ENV, raising=False)
    _, row, _, _, _, _, _ = setup(monkeypatch)
    client = NS(models=NS(get=Mock()))
    assert native.native_model_for_worker(client, row) is None
    client.models.get.assert_not_called()


@pytest.mark.parametrize(
    "state, launching, expected",
    [
        (State.SCHEDULED, False, False),
        (State.INITIALIZING, False, False),
        (State.DOWNLOADING, False, False),
        (State.STARTING, True, False),
        (State.STARTING, False, True),
    ],
)
def test_native_precreate_grace(monkeypatch, state, launching, expected):
    model, row, mgr, api, _, _, _ = setup(monkeypatch)
    row.state = state
    row.updated_at = datetime.now(timezone.utc)
    mgr._native_bw150_precreate_is_fresh = (
        serve_manager.ServeManager._native_bw150_precreate_is_fresh
    )
    mgr._advance_native_bw150_workload = Mock()
    if launching:
        mgr._starting_model_instances.add(row.id)
    serve_manager.ServeManager._reconcile_native_bw150_precreate(mgr, row, model)
    assert mgr._advance_native_bw150_workload.called is expected
    if expected:
        mgr._advance_native_bw150_workload.assert_called_once_with(row, model)
    api.get.assert_not_called()
    mgr._report_model_instance.assert_not_called()


@pytest.mark.parametrize(
    "case, expected",
    [
        ("same-expired", True),
        ("fresh-authority", False),
        ("new-attempt", False),
        ("new-state", False),
        ("draining", False),
        ("workload-arrived", False),
        ("missing-row", False),
    ],
)
def test_native_precreate_timeout_fence(monkeypatch, case, expected):
    model, row, mgr, api, _, _, _ = setup(monkeypatch)
    row.state = State.STARTING
    row.updated_at = datetime.now(timezone.utc) - timedelta(seconds=700)
    current = row.model_copy(deep=True)
    if case == "fresh-authority":
        current.updated_at = datetime.now(timezone.utc)
    elif case == "new-attempt":
        current.restart_count += 1
    elif case == "new-state":
        current.state = State.RUNNING
    elif case == "draining":
        current.draining_since = datetime.now(timezone.utc)
    elif case == "missing-row":
        current = None
    api.get.return_value = current
    mgr._native_bw150_precreate_is_fresh = (
        serve_manager.ServeManager._native_bw150_precreate_is_fresh
    )
    mgr._advance_native_bw150_workload = Mock()
    monkeypatch.setattr(
        serve_manager,
        "get_workload",
        Mock(return_value=object() if case == "workload-arrived" else None),
    )
    serve_manager.ServeManager._reconcile_native_bw150_precreate(mgr, row, model)
    api.get.assert_called_once_with(id=row.id, use_cache=False)
    mgr._advance_native_bw150_workload.assert_not_called()
    assert mgr._report_model_instance.called is expected
    if expected:
        mgr._report_model_instance.assert_called_once_with(
            row,
            fence_assignment=True,
            state=State.ERROR,
            state_message="Reviewed native BW150 preparation or start timed out.",
        )
