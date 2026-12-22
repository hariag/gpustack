import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import native_staged_worker_bootstrap as boot

def test_default_off_skips_registered_hook(monkeypatch):
    monkeypatch.delenv(boot.ENV,raising=False)
    mocked=Mock(side_effect=AssertionError("settings must not be touched in stock mode"))
    monkeypatch.setattr(boot,"_scope_guard",mocked)
    asyncio.run(boot.install_after_registration(object()))
    mocked.assert_not_called()

def test_private_plan_requires_non_symlink_owner_only(monkeypatch,tmp_path):
    base=tmp_path/"private"
    base.mkdir(mode=0o700)
    plan=base/"plan"
    plan.write_text("{}")
    plan.chmod(0o600)
    assert boot.private_json(plan)=={}
    plan.chmod(0o644)
    with pytest.raises(ValueError,match="invalid private staging plan"):
        boot.private_json(plan)
    link=base/"link"
    link.symlink_to(plan)
    with pytest.raises(OSError):
        boot.private_json(link)
    monkeypatch.setattr(boot.socket,"if_nameindex",lambda:[(1,"lo"),(2,"eth0")])
    with pytest.raises(ValueError,match="externally reachable"):
        boot._scope_guard()

def test_worker_registered_hook_first_actual_status_then_installs_once(monkeypatch,tmp_path):
    monkeypatch.setenv(boot.ENV,str(tmp_path/"unread-control-uses-fixture"))
    call=[]
    monkeypatch.setattr(boot.socket,"if_nameindex",lambda:[(1,"lo")])
    monkeypatch.setattr(boot,"private_json",lambda _:{})
    monkeypatch.setattr(boot,"build_material",lambda *_:("material",{},{}))
    def task(coro):
        call.append("launch-same-worker")
        coro.close()
    worker=SimpleNamespace(worker_ip=lambda:"127.0.0.1",_is_embedded=False,
            _worker_manager=SimpleNamespace(sync_worker_status=lambda:call.append("normal-specific-worker-status")),
            _serve_manager=object(),_create_async_task=task)
    monkeypatch.setattr(boot,"install_private_profile",lambda *_a,**_k:call.append("install-exact-private-profile"))
    asyncio.run(boot.install_after_registration(worker))
    assert call==["install-exact-private-profile","launch-same-worker"]


def test_waits_only_for_proper_unassigned_pending_then_same_worker_running():
    from datetime import datetime,timezone
    from gpustack.schemas.models import ModelInstancePublic
    State=boot.State
    worker=SimpleNamespace(worker_id=lambda:12)
    execution=dict(model_id=34,revision_id=56,execution_id="boom",prefill_id=1,decode_id=2)
    def row(role,worker_id=None,state=State.PENDING):
        now=datetime.now(timezone.utc)
        desired=ModelInstancePublic.model_validate(dict(id=1 if role=="prefill" else 2,name=role,
            role=role,worker_id=worker_id,worker_ip="127.0.0.1" if worker_id else None,
            pd_revision_id=56,model_id=34,model_name="model",
            group_id="34-boom",restart_count=0,state=state,source="local_path",
            local_path="/model",created_at=now,updated_at=now))
        dto=ModelInstancePublic.model_validate_json(desired.model_dump_json())
        assert not hasattr(dto,"deleted_at")
        return dto
    assert not boot.ready_roles(worker,execution,row("prefill"),row("decode"))
    for state in (State.PENDING,State.ANALYZING):
        assert not boot.ready_roles(worker,execution,row("prefill",None,state),row("decode",None,state))
    for state in (State.SCHEDULED,State.INITIALIZING,State.DOWNLOADING,State.STARTING):
        assert not boot.ready_roles(worker,execution,row("prefill",12,state),row("decode",12,State.RUNNING))
    assert boot.ready_roles(worker,execution,row("prefill",12,State.RUNNING),row("decode",12,State.RUNNING))
    with pytest.raises(ValueError,match="another Worker"):
        boot.ready_roles(worker,execution,row("prefill",77),row("decode"))
    with pytest.raises(ValueError,match="invalid unassigned"):
        boot.ready_roles(worker,execution,row("prefill",None,State.RUNNING),row("decode"))
    with pytest.raises(ValueError,match="identity changed"):
        boot.ready_roles(worker,{**execution,"prefill_id":99},row("prefill",None,State.ANALYZING),row("decode"))


def test_optional_wait_timeout_and_bad_plan_cannot_exit_the_real_gather(monkeypatch,caplog):
    calls=[]
    async def failed_router(*_):
        raise TimeoutError("private stage observer reaches its hard deadline")
    async def heartbeat():
        await asyncio.sleep(0)
        calls.append("standard Worker heartbeat survived")
    async def failed_plan(worker,file):
        raise ValueError("bad manifest")
    monkeypatch.setattr(boot,"run_private_router",failed_router)
    monkeypatch.setattr(boot,"_install_after_registration",failed_plan)
    monkeypatch.setenv(boot.ENV,"/private/path")
    async def both():
        await asyncio.gather(boot._isolated_private_router(None,None,None,None),
                             boot.install_after_registration(None),heartbeat())
    asyncio.run(both())
    assert calls==["standard Worker heartbeat survived"]
    assert "PRIVATE_STAGED_ROUTER_DISABLED error_type=TimeoutError" in caplog.text
    assert "PRIVATE_STAGED_PROFILE_DISABLED error_type=ValueError" in caplog.text
    assert "/private/path" not in caplog.text

def test_worker_global_cancellation_is_not_swallowed(monkeypatch):
    async def cancelled_router(*_):
        raise asyncio.CancelledError()
    monkeypatch.setattr(boot,"run_private_router",cancelled_router)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(boot._isolated_private_router(None,None,None,None))
