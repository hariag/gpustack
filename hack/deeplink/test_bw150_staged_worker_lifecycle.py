"""Private owner integration into normal Worker prepare/start/stop boundaries."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from gpustack.schemas.deeplink_staged_host import (
    BW150StagedBoundRole,
    BW150StagedRolePreparationV1,
    BW150StagedRolePorts,
    BW150StagedRoleStartV1,
    BW150StagedRuntimeArtifact,
)
from gpustack.schemas.models import ModelInstanceStateEnum as State
from gpustack.worker import deeplink_staged_worker as staged
from gpustack.worker import serve_manager
from hack.deeplink.test_bw150_cdi_worker_lifecycle import setup
from hack.deeplink.test_bw150_staged_review_contract import staged_fixture


def fixture(monkeypatch, tmp_path):
    model, row, manager, api, *_ = setup(monkeypatch)
    _, profile, doc, _, _ = staged_fixture(tmp_path)
    model.disaggregation.deeplink_staged_profile = profile
    model.disaggregation.mode = "custom"
    native = api.read_native_bw150_start_v1.return_value
    bound = BW150StagedBoundRole.model_validate(
        native.inputs.role_binding.model_dump()
        | {
            "artifact": BW150StagedRuntimeArtifact.model_validate(
                doc["artifact"]
            ).model_dump(),
            "minimum_vram_bytes": 512,
        }
    )
    start = BW150StagedRoleStartV1(
        model_id=row.model_id,
        revision_id=row.pd_revision_id,
        model_instance_id=row.id,
        execution_id=native.inputs.execution_id,
        restart_count=2,
        role_binding=bound,
        ports=BW150StagedRolePorts(api=30000),
        resolved_model_path=row.resolved_path,
        accelerator="BW150",
        runtime="dcu",
        transport="dlslime-staged-host",
    )
    prep = BW150StagedRolePreparationV1(
        model_id=row.model_id,
        revision_id=row.pd_revision_id,
        model_instance_id=row.id,
        execution_id=start.execution_id,
        restart_count=2,
        role=row.role,
        transport="dlslime-staged-host",
    )
    api.prepare_staged_bw150_v1 = Mock(return_value=prep)
    api.read_staged_bw150_start_v1 = Mock(return_value=start)
    owner = NS(
        accepts=Mock(return_value=True), start=Mock(), stop=Mock(return_value=None)
    )
    manager._staged_bw150_runtime = owner
    manager._clientset.models = NS(get=Mock(return_value=model))

    def allocate(mi, *_):
        mi.port, mi.ports, mi.named_ports = 30000, [30000], None

    manager._assign_ports = Mock(side_effect=allocate)
    return model, row, manager, api, owner, allocate


def test_staged_normal_prepare_and_start_revalidate(monkeypatch, tmp_path):
    model, row, manager, api, owner, allocate = fixture(monkeypatch, tmp_path)
    row.state = State.SCHEDULED
    row.port, row.ports, row.named_ports = None, [], None
    row.resolved_path = None
    staged.advance_staged_bw150_lifecycle(manager, row, model)
    api.prepare_staged_bw150_v1.assert_called_once_with(row.id, 2)
    manager._report_model_instance.assert_called_once()
    assert (
        manager._report_model_instance.call_args.kwargs["state"] == State.INITIALIZING
    )
    assert manager._report_model_instance.call_args.kwargs["ports"] == [30000]
    owner.start.assert_not_called()
    row.state = State.STARTING
    row.resolved_path = api.read_staged_bw150_start_v1.return_value.resolved_model_path
    allocate(row)

    def start(_, current, start, meta, *, still_starting):
        assert (
            current.id == row.id
            and start.role_binding.device.gpu_index == row.gpu_indexes[0]
        )
        assert meta.name == row.get_deployment_metadata(row.worker_id).name
        assert still_starting()

    owner.start.side_effect = start
    staged.advance_staged_bw150_lifecycle(manager, row, model)
    owner.start.assert_called_once()
    assert api.read_staged_bw150_start_v1.call_count == 3
    assert not manager._starting_model_instances
    api.prepare_native_bw150_v1.assert_not_called()
    api.read_native_bw150_start_v1.assert_not_called()
    manager._handle_model_instance_launch_failure.assert_not_called()


@pytest.mark.parametrize(
    "case",
    [
        "stale-event",
        "start-mismatch",
        "outside-scope",
        "changed-authority",
        "initializing",
        "downloading",
    ],
)
def test_staged_launch_refuses_stale_or_unreviewed(monkeypatch, tmp_path, case):
    model, row, manager, api, owner, allocate = fixture(monkeypatch, tmp_path)
    row.state = State.STARTING
    allocate(row)
    observed = row.model_copy(deep=True)
    if case == "stale-event":
        observed.restart_count -= 1
    elif case == "start-mismatch":
        api.read_staged_bw150_start_v1.return_value = (
            api.read_staged_bw150_start_v1.return_value.model_copy(
                update={"restart_count": 3}
            )
        )
    elif case == "outside-scope":
        owner.accepts.return_value = False
    elif case == "changed-authority":
        new = row.model_copy(update={"restart_count": 3})
        api.get.side_effect = [row, new]
    elif case == "initializing":
        observed.state = State.INITIALIZING
    elif case == "downloading":
        observed.state = State.DOWNLOADING
    staged.advance_staged_bw150_lifecycle(manager, observed, model)
    owner.start.assert_not_called()
    assert not manager._starting_model_instances
    if case in ("start-mismatch", "outside-scope"):
        manager._handle_model_instance_launch_failure.assert_called_once()
    else:
        manager._handle_model_instance_launch_failure.assert_not_called()


def test_owner_callback_rechecks_after_expensive_preparation(monkeypatch, tmp_path):
    model, row, manager, api, owner, allocate = fixture(monkeypatch, tmp_path)
    row.state = State.STARTING
    allocate(row)
    api.get.side_effect = [row, row, row.model_copy(update={"restart_count": 3})]
    owner.start.side_effect = lambda *args, **kw: (
        pytest.fail("stale start revalidated") if kw["still_starting"]() else None
    )
    staged.advance_staged_bw150_lifecycle(manager, row, model)
    owner.start.assert_called_once()
    manager._handle_model_instance_launch_failure.assert_not_called()


def test_staged_model_selection_requires_installed_exact_owner(monkeypatch, tmp_path):
    model, row, manager, _, owner, _ = fixture(monkeypatch, tmp_path)
    assert staged.staged_model_for_worker(manager, row) is model
    owner.accepts.return_value = False
    assert staged.staged_model_for_worker(manager, row) is None
    manager._staged_bw150_runtime = None
    assert staged.staged_model_for_worker(manager, row) is None


@pytest.mark.parametrize(
    "result, orphan, expected",
    [
        (False, False, False),
        (True, False, True),
        (None, True, False),
        (None, False, None),
    ],
)
def test_staged_stop_owner_or_orphan_never_stock_deletes(
    monkeypatch, tmp_path, result, orphan, expected
):
    _, row, manager, _, owner, _ = fixture(monkeypatch, tmp_path)
    owner.stop.return_value = result
    actual = Mock(
        return_value=(
            NS(labels={"gpustack.ai/native-backend": staged.STAGED_BACKEND})
            if orphan
            else None
        )
    )
    monkeypatch.setattr(staged, "get_workload", actual)
    assert staged.stop_staged_bw150_owned(manager, row) is expected
    if result is not None:
        actual.assert_not_called()


@pytest.mark.parametrize(
    "result, deleted", [(False, False), (True, False), (None, True)]
)
def test_manager_stop_respects_staged_owner(monkeypatch, tmp_path, result, deleted):
    _, row, manager, _, owner, _ = fixture(monkeypatch, tmp_path)
    manager._model_instance_by_instance_id = {row.id: row}
    manager._stop_container_log_persistence = Mock()
    manager._is_provisioning = Mock(return_value=False)
    manager._forget_stopped_model_instance = Mock()
    monkeypatch.setattr(
        serve_manager, "stop_staged_bw150_owned", Mock(return_value=result)
    )
    delete = Mock()
    monkeypatch.setattr(serve_manager, "delete_workload", delete)
    serve_manager.ServeManager._stop_assigned_model_instance.__wrapped__(
        manager,
        row,
        clear_restart_backoff=True,
        delete_logs=False,
    )
    assert delete.called is deleted
    assert manager._forget_stopped_model_instance.called is (result is not False)
