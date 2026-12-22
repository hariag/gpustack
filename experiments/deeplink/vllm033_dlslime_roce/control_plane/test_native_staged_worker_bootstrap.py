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
    assert call==["normal-specific-worker-status","install-exact-private-profile","launch-same-worker"]


def test_waits_only_for_proper_unassigned_pending_then_same_worker_running():
    from datetime import datetime,timezone
    from gpustack.schemas.models import ModelInstancePublic
    State=boot.State
    worker=SimpleNamespace(worker_id=lambda:12)
    execution=dict(model_id=34,revision_id=56,execution_id="boom")
    def row(role,worker_id=None,state=State.PENDING):
        now=datetime.now(timezone.utc)
        desired=ModelInstancePublic.model_validate(dict(id=1 if role=="prefill" else 2,name=role,
            role=role,worker_id=worker_id,pd_revision_id=56,model_id=34,model_name="model",
            group_id="34-boom",restart_count=0,state=state,source="local_path",
            local_path="/model",created_at=now,updated_at=now))
        dto=ModelInstancePublic.model_validate_json(desired.model_dump_json())
        assert not hasattr(dto,"deleted_at")
        return dto
    assert not boot.ready_roles(worker,execution,row("prefill"),row("decode"))
    assert boot.ready_roles(worker,execution,row("prefill",12,State.RUNNING),row("decode",12,State.RUNNING))
    with pytest.raises(ValueError,match="changed"):
        boot.ready_roles(worker,execution,row("prefill",77),row("decode"))
    with pytest.raises(ValueError,match="changed"):
        boot.ready_roles(worker,execution,row("prefill",None,State.RUNNING),row("decode"))
