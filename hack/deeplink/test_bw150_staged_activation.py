"""Explicit isolated activation never weakens public or physical admission."""

import hashlib
import json
from datetime import timedelta
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from fastapi import Response

from gpustack.api.exceptions import ConflictException
from gpustack.policies.worker_filters.pd_mode_filter import PDModeRuntimeFilter
from gpustack.routes import model_instances as routes
from gpustack.server.pd import deeplink_reservation_seal as seal
from gpustack.server.pd.deeplink_staged_activation import (
    STAGED_ENABLE_ENV,
    eligible_staged_worker,
)
from gpustack.worker import deeplink_staged_bootstrap as bootstrap
from hack.deeplink.test_bw150_staged_scheduler import staged_setup, db
from hack.deeplink.test_bw150_staged_worker_routes import (
    fixture as route_fixture,
    launch_config,
)


async def activation_fixture(db, monkeypatch, tmp_path):
    model, rows, worker_lock, _, args, _, _ = await staged_setup(
        db, monkeypatch, tmp_path
    )
    from gpustack.server.pd import deeplink_scheduled_binding as binding

    model.disaggregation = binding.load_pd_execution_model.return_value.disaggregation
    from gpustack.schemas.models import PDModeEnum

    model.disaggregation.mode = PDModeEnum.CUSTOM
    worker = worker_lock.return_value
    inventory = worker.status.native_bw150_inventory
    worker.status.gpu_devices = [
        NS(
            vendor="hygon",
            name="BW150",
            type="dtk",
            index=d.gpu_index,
            uuid=d.gpu_uuid,
            device_index=d.device_index,
        )
        for d in inventory.devices
    ]
    return model, rows, worker, args


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "eligible",
        "off",
        "other-ip",
        "stale",
        "mixed",
        "wrong-device",
        "no-policy",
        "wrong-worker",
    ],
)
async def test_staged_filter_is_explicit_and_exact(db, monkeypatch, tmp_path, case):
    model, _, worker, args = await activation_fixture(db, monkeypatch, tmp_path)
    monkeypatch.setenv(STAGED_ENABLE_ENV, "1")
    now = args["now"]
    if case == "off":
        monkeypatch.delenv(STAGED_ENABLE_ENV)
    elif case == "other-ip":
        worker.ip = "10.0.33.180"
    elif case == "stale":
        now += timedelta(minutes=6)
    elif case == "mixed":
        worker.status.gpu_devices[0].name = "BW100"
    elif case == "wrong-device":
        worker.status.gpu_devices[0].uuid = "GPU-999"
    elif case == "no-policy":
        monkeypatch.delenv("GPUSTACK_DEEPLINK_BW150_STAGED_REVIEW_POLICY_FILE")
    elif case == "wrong-worker":
        worker.worker_uuid = "other-worker"
    profile = model.disaggregation.deeplink_staged_profile
    assert eligible_staged_worker(worker, profile, now=now) is (case == "eligible")
    if case != "stale":
        candidates, _ = await PDModeRuntimeFilter(model).filter([worker])
        assert bool(candidates) is (case == "eligible")


@pytest.mark.asyncio
async def test_explicit_isolated_seal_dispatch(db, monkeypatch, tmp_path):
    model, rows, _, _ = await activation_fixture(db, monkeypatch, tmp_path)
    session = NS(rollback=AsyncMock())
    mock = AsyncMock(return_value=object())
    monkeypatch.setattr(seal, "seal_staged_bw150_placement", mock)
    monkeypatch.delenv(STAGED_ENABLE_ENV, raising=False)
    assert not await seal.guard_native_bw150_placement(
        session, model, list(rows.values())
    )
    mock.assert_not_awaited()
    session.rollback.assert_awaited_once()
    monkeypatch.setenv(STAGED_ENABLE_ENV, "1")
    assert await seal.guard_native_bw150_placement(session, model, list(rows.values()))
    mock.assert_awaited_once_with(session, model, list(rows.values()))


@pytest.mark.asyncio
async def test_private_route_activation_can_be_revoked(
    launch_config, monkeypatch, tmp_path
):
    _, readers = route_fixture(launch_config, monkeypatch, tmp_path)
    monkeypatch.delenv(STAGED_ENABLE_ENV)
    with pytest.raises(ConflictException):
        await routes.prepare_staged_bw150_v1(
            launch_config.session, launch_config.ctx, 2, Response(), 4
        )
    readers[0].assert_not_awaited()


def package(tmp_path):
    root = tmp_path / "reviewed"
    root.mkdir(mode=0o700)
    entry = root / bootstrap.ENTRY
    entry.write_text("async def install(worker): pass\n")
    entry.chmod(0o600)
    manifest = root / bootstrap.MANIFEST
    entries = {
        bootstrap.ENTRY: "sha256:" + hashlib.sha256(entry.read_bytes()).hexdigest()
    }
    manifest.write_text(json.dumps({"version": 1, "entries": entries}, sort_keys=True))
    manifest.chmod(0o600)
    digest = "sha256:" + hashlib.sha256(manifest.read_bytes()).hexdigest()
    return root, entry, manifest, digest


@pytest.mark.parametrize(
    "case",
    ["valid", "manifest", "bytes", "extra", "symlink", "unsafe-mode", "missing-entry"],
)
def test_reviewed_adapter_package_exact_files(tmp_path, case):
    root, entry, manifest, digest = package(tmp_path)
    if case == "valid":
        checked, source = bootstrap.read_reviewed_adapter_package(str(root), digest)
        assert checked == root and source == entry.read_bytes()
        return
    if case == "manifest":
        digest = "sha256:" + "0" * 64
    elif case == "bytes":
        entry.write_text("changed")
    elif case == "extra":
        (root / "unexpected.py").write_text("bad")
    elif case == "symlink":
        entry.unlink()
        target = tmp_path / "outside"
        target.write_text("async def install(worker): pass\n")
        entry.symlink_to(target)
    elif case == "unsafe-mode":
        entry.chmod(0o666)
    elif case == "missing-entry":
        entry.unlink()
    with pytest.raises((ValueError, OSError)):
        bootstrap.read_reviewed_adapter_package(str(root), digest)


@pytest.mark.asyncio
async def test_bootstrap_off_and_external_namespace_denied(monkeypatch):
    monkeypatch.delenv(STAGED_ENABLE_ENV, raising=False)
    await bootstrap.install_after_registration(object())
    monkeypatch.setenv(STAGED_ENABLE_ENV, "1")
    worker = NS(_is_embedded=False, worker_ip=lambda: "127.0.0.1")
    monkeypatch.setattr(
        bootstrap.socket, "if_nameindex", lambda: [(1, "lo"), (2, "eth0")]
    )
    with pytest.raises(ValueError, match="isolated"):
        await bootstrap.install_after_registration(worker)
