"""Exact native plan types with a no-device CPU subprocess runtime fixture."""
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
from time import monotonic,sleep
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gpustack_runtime.deployer.__types__ import (
    ContainerMountModeEnum,DevicesMaterial,
)
from gpustack_runtime.deployer.docker import DockerDeployer,DockerWorkloadPlan
from gpustack_runtime.detector import ManufacturerEnum
from gpustack.server.pd.deeplink_role_start import resolve_native_bw150_role_start
from gpustack.schemas.deeplink_local_launch import BW150RoleStartV1
from gpustack.worker.backends.deeplink_bw150_manifest import model_tree_v1_digest
from gpustack.worker.backends.deeplink_bw150 import (
    PREFLIGHT_PATH,MANIFEST_PATH,native_bw150_cdi_role_workload,
)
from gpustack.worker.deeplink_bw150_worker import OWNER_LABEL
from gpustack_runtime import envs as runtime_envs
from hack.deeplink.test_bw150_role_start import data

from session_ledger import Bound
from test_worker_sidecar_supervisor import CPU_TEST_DLSLIME
from worker_model_entry import MODEL_MOUNT,PLUGIN_MOUNT,ROLE_CONFIG,STAGE_MOUNT,engine_argv,main
from worker_role_runtime import (
    STAGED_MANIFEST,STAGED_PREFLIGHT,ReviewedStagedPolicy,WorkerRoleOwner,prepare_staged_role,
)
from worker_sidecar_supervisor import ReviewedProgram

HERE=Path(__file__).resolve().parent


def wait_for(fn,seconds=5):
    end=monotonic()+seconds
    while monotonic()<end:
        v=fn()
        if v:return v
        sleep(.02)
    raise RuntimeError("expected fixture event")


def role_inputs(tmp_path,monkeypatch):
    monkeypatch.setattr(runtime_envs,"GPUSTACK_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY","CDI")
    monkeypatch.setattr(runtime_envs,"GPUSTACK_RUNTIME_DOCKER_CDI_SPECS_GENERATE",False)
    plugin=Path(os.environ["DLSLIME_PINNED_PLUGIN_DIR"]).resolve()
    pins=tuple((p.name,hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted(plugin.iterdir()))
    model_root=tmp_path/"weights"
    model_root.mkdir()
    (model_root/"config.json").write_text("{}")
    (model_root/"test.safetensors").write_bytes(b"synthetic weight tree")
    approved_role="sha256:"+hashlib.sha256((HERE/"worker_model_entry.py").read_bytes()).hexdigest()
    roles={}
    for role in ("prefill","decode"):
        model,member,peer,pair=data(role)
        native=resolve_native_bw150_role_start(model,member,peer,pair,role=role)
        artifact=native.role_binding.artifact.model_copy(update={
            "model_tree_v1_digest":model_tree_v1_digest(model_root),
            "role_program_digest":approved_role,
        })
        binding=native.role_binding.model_copy(update={"artifact":artifact})
        launch=BW150RoleStartV1(inputs=native.model_copy(update={"role_binding":binding}),
                               restart_count=2,resolved_model_path=str(model_root))
        stage=tmp_path/f"stage-{role}"
        stage.mkdir(mode=0o700)
        role_generation=f"{binding.server_generation}/2"
        roles[role]=dict(start=launch,verified_image_id=artifact.image_config_digest,
            verified_image_labels={"org.opencontainers.image.base.digest":artifact.base_manifest.rsplit("@",1)[1]},
            configured_cdi_devices=frozenset({"hygon.com/dcu="+binding.device.gpu_uuid}),
            served_model="fixture-model",worker_metadata_name=f"fixture-role-{role}",
            plugin_dir=plugin,stage_dir=stage,source_generation=role_generation,
            actual_inventory_generation=binding.server_generation,
            policy=ReviewedStagedPolicy(True,artifact.image_config_digest,approved_role,"b"*64,pins,
                                        stage.stat().st_uid,stage.stat().st_gid))
    roles["decode"]["source_generation"]=roles["prefill"]["source_generation"]
    return roles


def test_experiment_default_off_and_rejects_unreviewed_binding(tmp_path,monkeypatch):
    raw=role_inputs(tmp_path,monkeypatch)["prefill"]
    with pytest.raises(ValueError,match="disabled"):
        prepare_staged_role(**{**raw,"policy":ReviewedStagedPolicy()})
    with pytest.raises(ValueError,match="unreviewed"):
        prepare_staged_role(**{**raw,"verified_image_id":"sha256:"+"7"*64})
    with pytest.raises(ValueError,match="source generation"):
        prepare_staged_role(**{**raw,"source_generation":"incorrect"})
    with pytest.raises(ValueError,match="does not own"):
        prepare_staged_role(**{**raw,"policy":replace(raw["policy"],runtime_uid=raw["policy"].runtime_uid+1)})


@pytest.mark.parametrize("role",["prefill","decode"])
def test_official_workload_plan_single_cdi_and_actual_pinned_vllm_args(tmp_path,monkeypatch,role):
    raw=role_inputs(tmp_path,monkeypatch)[role]
    exp=prepare_staged_role(**raw)
    plan=exp.plan
    c,=plan.containers
    assert not c.execution.privileged and c.execution.capabilities.drop==["ALL"]
    assert (plan.run_as_user,plan.run_as_group)==(raw["policy"].runtime_uid,raw["policy"].runtime_gid)
    assert c.execution.args[5:]==[role,"/opt/deeplink/staged-role.json"]
    assert c.execution.command==["/usr/local/bin/python3","/opt/deeplink/staged-bw150-preflight.py"]
    assert {f.path for f in c.files}=={STAGED_PREFLIGHT,STAGED_MANIFEST,ROLE_CONFIG}
    assert all(f.mode==0o444 for f in c.files)
    old=native_bw150_cdi_role_workload(
        raw["start"],image_id=raw["verified_image_id"],image_labels=raw["verified_image_labels"],
        configured_cdi_devices=raw["configured_cdi_devices"],served_model=raw["served_model"],
        workload_name=raw["worker_metadata_name"],listen_address="127.0.0.1",
    ).containers[0]
    assert old.execution.command==["/usr/local/bin/python3",PREFLIGHT_PATH]
    before={f.path:f.content for f in old.files}
    after={f.path:f.content for f in c.files}
    assert before[PREFLIGHT_PATH]==after[STAGED_PREFLIGHT] and before[MANIFEST_PATH]==after[STAGED_MANIFEST]
    mounts={m.path:m.mode for m in c.mounts}
    assert PLUGIN_MOUNT=="/opt/deeplink/staged-plugin" and STAGE_MOUNT=="/opt/deeplink/staged-kv"
    assert mounts[MODEL_MOUNT]==mounts[PLUGIN_MOUNT]==ContainerMountModeEnum.ROX
    assert mounts[STAGE_MOUNT]==(ContainerMountModeEnum.RWX if role=="prefill" else ContainerMountModeEnum.ROX)
    cfg=json.loads(next(f.content for f in c.files if f.path==ROLE_CONFIG))
    args=engine_argv(role,cfg)
    kv=json.loads(args[-1])
    assert args[args.index("--host")+1]=="127.0.0.1"
    assert kv["kv_load_failure_policy"]=="fail" and kv["kv_connector_module_path"]==(
        "kv_p_stage" if role=="prefill" else "kv_d_stage")
    assert kv["kv_connector_extra_config"]["generation"]==raw["source_generation"]
    assert kv["kv_connector_extra_config"]["stage_dir"]==STAGE_MOUNT
    assert "--nixl-port" not in c.execution.args and "--lmcache-port" not in c.execution.args
    deployer=object.__new__(DockerDeployer)
    deployer._materials={"HYGON_VISIBLE_DEVICES":DevicesMaterial(
        manufacturer=ManufacturerEnum.HYGON,cdi="hygon.com/dcu",runtime_values={"0":"0","1":"1"})}
    docker_create=Mock(return_value=SimpleNamespace(id="never-run-test-options"))
    deployer._client=SimpleNamespace(containers=SimpleNamespace(create=docker_create))
    deployer._mutate_create_options=lambda opts:opts
    monkeypatch.setattr(deployer,"_reuse_or_remove_container",Mock(return_value=None))
    monkeypatch.setattr(deployer,"_get_image",Mock(return_value=raw["verified_image_id"]))
    monkeypatch.setattr(deployer,"_upload_ephemeral_files",Mock())
    deployer._create_containers(DockerWorkloadPlan(**vars(plan)),{},SimpleNamespace(id="fake-pause"))
    opts=docker_create.call_args.kwargs
    assert not opts["privileged"] and opts["cap_drop"]==["ALL"]
    assert opts["device_requests"][0]["DeviceIDs"]==["hygon.com/dcu="+exp.runtime.accelerator_id]


def test_role_program_refuses_old_root_layout():
    with pytest.raises(ValueError,match="private staged role mounts"):
        main("prefill","/gpustack/deeplink/staged-role.json")


def test_worker_owner_will_not_launch_stale_or_remove_replacement(tmp_path,monkeypatch):
    role=prepare_staged_role(**role_inputs(tmp_path,monkeypatch)["prefill"])
    create,remove=Mock(),Mock()
    replacement=SimpleNamespace(name=role.plan.name,labels={OWNER_LABEL:"different-native-attempt"})
    allow=False
    owner=WorkerRoleOwner(role,create_workload=create,get_workload=lambda _:replacement,
        remove_bound_workload=remove,matches_assignment=lambda _:allow,
        verified_running=lambda _role,_actual:False,engine_quiescent=lambda _:True)
    with pytest.raises(ValueError,match="stale native"):owner.start()
    allow=True
    with pytest.raises(ValueError,match="another runtime"):owner.start()
    assert owner.stop()
    create.assert_not_called();remove.assert_not_called()


def test_process_runtime_owner_start_sidecars_receipts_and_bound_cleanup(tmp_path,monkeypatch):
    inputs=role_inputs(tmp_path,monkeypatch)
    p,d=(prepare_staged_role(**inputs[role]) for role in ("prefill","decode"))
    sandbox=tmp_path/"cpu-abi"
    sandbox.mkdir()
    (sandbox/"dlslime.py").write_text(CPU_TEST_DLSLIME)
    api=sandbox/"vllm"/"entrypoints"/"openai"
    api.mkdir(parents=True)
    (api/"api_server.py").write_text(
        "import json,os,signal,sys\n"
        "kv=json.loads(sys.argv[-1]); assert kv['kv_load_failure_policy']=='fail'\n"
        "with open(os.environ['FIXTURE_READY'],'w') as f: f.write(kv['kv_connector'])\n"
        "signal.pause()\n")
    program=ReviewedProgram(Path(sys.executable),HERE/"worker_dlslime_sidecar.py",
        hashlib.sha256((HERE/"worker_dlslime_sidecar.py").read_bytes()).hexdigest(),
        "fixture",(("PYTHONPATH",str(sandbox)),))
    children={}
    owners={}
    sidecars={}
    removed=[]
    sockets=tempfile.TemporaryDirectory(prefix="wr-")

    def get(name):
        item=children.get(name)
        return item if item and item.child.poll() is None else None

    def create(plan):
        assert get(plan.name) is None
        container,=plan.containers
        role=container.execution.args[5]
        cfg=json.loads(next(f.content for f in container.files if f.path==ROLE_CONFIG))
        ready=tmp_path/(plan.name+".ready")
        child=subprocess.Popen(engine_argv(role,cfg),stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,
            env={"PATH":"/usr/bin:/bin","PYTHONPATH":str(sandbox),"FIXTURE_READY":str(ready)})
        children[plan.name]=SimpleNamespace(name=plan.name,labels=plan.labels,child=child,ready=ready)

    def remove(name,identity):
        status=get(name)
        assert status and status.labels[OWNER_LABEL]==identity
        os.killpg(status.child.pid,signal.SIGTERM)
        status.child.wait(timeout=3)
        removed.append(name)

    try:
        for role in (p,d):
            name=role.plan.name
            control=Path(sockets.name)/name
            control.mkdir(mode=0o700)
            owner=WorkerRoleOwner(role,create_workload=create,get_workload=get,
                remove_bound_workload=remove,matches_assignment=lambda _:True,
                verified_running=lambda _,status:status.ready.is_file(),
                engine_quiescent=lambda _,n=name:get(n) is None)
            owners[name]=owner
            with pytest.raises(ValueError,match="verified RUNNING"):owner.sidecar(control,program)
            owner.start()
            owner.start()
            wait_for(lambda:children[name].ready.is_file())
            sidecars[name]=owner.sidecar(control,program)

        source,sink=(sidecars[x.plan.name] for x in (p,d))
        attempt="f"*32
        source.open(attempt);sink.open(attempt)
        qp1=wait_for(lambda:source.descriptor(attempt))
        qp2=wait_for(lambda:sink.descriptor(attempt))
        source.connect(attempt,qp2);sink.connect(attempt,qp1)
        pair=wait_for(lambda:source.ready(attempt))
        assert wait_for(lambda:sink.ready(attempt))==pair
        packet=(b"actual CPU fixture model role stage "*170000)[:5505024]
        assert len(packet)==5505024
        (p.stage/(attempt+".kv")).write_bytes(packet)
        bound=Bound(attempt,pair,hashlib.sha256(packet).hexdigest(),len(packet))
        source.submit(bound);sink.submit(bound)
        sink.allow_receive(bound)
        source.allow_send(wait_for(lambda:sink.sink_arm(bound)))
        assert wait_for(lambda:source.receipt(bound))==wait_for(lambda:sink.receipt(bound))==bound
        assert (d.stage/(attempt+".kv")).read_bytes()==packet
        # At the first stop call the ordinary engine is deliberately still
        # running. The stage isn't deleted until the approved stop completes.
        assert owners[d.plan.name].stop() and owners[p.plan.name].stop()
        assert not list(p.stage.iterdir()) and not list(d.stage.iterdir())
        assert set(removed)=={p.plan.name,d.plan.name}
        assert all(c.child.poll() is not None for c in children.values())
    finally:
        for owner in owners.values():
            owner.stop()
        for value in children.values():
            if value.child.poll() is None:
                os.killpg(value.child.pid,signal.SIGKILL)
                value.child.wait(timeout=2)
        sockets.cleanup()
