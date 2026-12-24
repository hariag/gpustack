from types import SimpleNamespace as NS
from unittest.mock import Mock, MagicMock

import pytest

from gpustack.schemas.models import ModelInstanceStateEnum as State
from gpustack.worker import deeplink_staged_worker as staged
from gpustack.worker import deeplink_staged_runtime as runtime
from gpustack.worker import workload_cleaner
from gpustack.worker import serve_manager
from hack.deeplink.test_bw150_staged_runtime_owner import owner_fixture
from hack.deeplink.test_bw150_staged_worker_lifecycle import fixture


def started_owner(monkeypatch, tmp_path):
    _, row, manager, api, start, _, owner, workloads, _, remove, _, _, close = (
        owner_fixture(monkeypatch, tmp_path)
    )
    metadata = row.get_deployment_metadata(manager._worker_id)
    owner.start(manager, row, start, metadata, still_starting=lambda: True)
    api.get.return_value = row.model_copy(update={"state": State.RUNNING})
    owner.sidecar_for_running_attempt(row.id, 2)
    monkeypatch.setattr(staged, "get_workload", workloads.get)
    return row, manager, owner, workloads, metadata, remove, close


def test_permanent_delete_after_fenced_restart_drains_exact_owned_old_attempt(
    monkeypatch, tmp_path
):
    row, manager, owner, workloads, metadata, remove, close = started_owner(
        monkeypatch, tmp_path
    )
    deleted = row.model_copy(update={"restart_count": 3})
    assert staged.stop_staged_bw150_owned(manager, deleted, permanent=True) is True
    remove.assert_called_once_with(metadata.name)
    assert close.call_count == 2
    assert owner.stop(row.id, 2) is None
    assert workloads == {}


def test_newer_nonpermanent_stop_keeps_guarded_old_attempt(monkeypatch, tmp_path):
    row, manager, _, workloads, metadata, remove, _ = started_owner(
        monkeypatch, tmp_path
    )
    newer = row.model_copy(update={"restart_count": 3})
    assert staged.stop_staged_bw150_owned(manager, newer) is False
    assert metadata.name in workloads
    remove.assert_not_called()


def test_stale_delete_does_not_stop_newer_owned_attempt(monkeypatch, tmp_path):
    row, manager, _, workloads, metadata, remove, close = started_owner(
        monkeypatch, tmp_path
    )
    stale = row.model_copy(update={"restart_count": 1})
    assert staged.stop_staged_bw150_owned(manager, stale, permanent=True) is False
    assert metadata.name in workloads
    remove.assert_not_called()
    close.assert_not_called()


def test_delete_never_reaps_mismatched_workload_identity(monkeypatch, tmp_path):
    row, manager, _, workloads, metadata, remove, _ = started_owner(
        monkeypatch, tmp_path
    )
    workloads[metadata.name].labels[runtime.OWNER_LABEL] = "unverified"
    newer = row.model_copy(update={"restart_count": 3})
    assert staged.stop_staged_bw150_owned(manager, newer, permanent=True) is False
    assert metadata.name in workloads
    remove.assert_not_called()


def test_permanent_delete_waits_for_old_sidecar_drain(monkeypatch, tmp_path):
    row, manager, owner, workloads, metadata, remove, close = started_owner(
        monkeypatch, tmp_path
    )
    newer = row.model_copy(update={"restart_count": 3})
    close.side_effect = [["pending"], ["pending"], [], []]
    assert staged.stop_staged_bw150_owned(manager, newer, permanent=True) is False
    remove.assert_called_once_with(metadata.name)
    assert owner.role_stopped(row.id, 2)
    assert staged.stop_staged_bw150_owned(manager, newer, permanent=True) is True
    assert workloads == {}


def test_generic_orphan_cleaner_cannot_delete_unowned_staged_workload(monkeypatch):
    client = MagicMock()
    client.model_instances.list.return_value = NS(items=[])
    cleaner = workload_cleaner.WorkloadCleaner(lambda: 1, lambda: client)
    old = "2020-01-01T00:00:00Z"
    staged_workload = NS(
        name="old-staged",
        labels={"gpustack.ai/native-backend": staged.STAGED_BACKEND},
        created_at=old,
    )
    normal_workload = NS(name="normal-orphan", labels={}, created_at=old)
    monkeypatch.setattr(
        workload_cleaner, "list_workloads", lambda: [staged_workload, normal_workload]
    )
    delete = Mock()
    monkeypatch.setattr(workload_cleaner, "delete_workload", delete)
    cleaner.cleanup_orphan_workloads()
    delete.assert_called_once_with("normal-orphan")


def test_manager_signals_permanent_delete_to_staged_owner(monkeypatch, tmp_path):
    _, row, manager, _, _, _ = fixture(monkeypatch, tmp_path)
    manager._model_instance_by_instance_id = {row.id: row}
    stop = Mock(return_value=False)
    monkeypatch.setattr(serve_manager, "stop_staged_bw150_owned", stop)
    serve_manager.ServeManager._stop_assigned_model_instance.__wrapped__(
        manager, row, clear_restart_backoff=True, delete_logs=True
    )
    stop.assert_called_once_with(manager, row, permanent=True)
