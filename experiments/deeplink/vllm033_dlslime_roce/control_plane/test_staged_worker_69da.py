"""Exact normal Worker planner and lifecycle tests, no model or Docker socket."""
import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from gpustack_runtime import envs as runtime_envs
from gpustack_runtime.deployer.__types__ import DevicesMaterial
from gpustack_runtime.deployer.docker import DockerDeployer,DockerWorkloadPlan
from gpustack_runtime.detector import ManufacturerEnum

from gpustack.schemas.deeplink_local_launch import BW150RoleStartV1
from gpustack.server.pd.deeplink_role_start import resolve_native_bw150_role_start
from gpustack.worker import deeplink_bw150_worker as lifecycle
from gpustack.worker.backends.deeplink_bw150 import native_bw150_cdi_role_workload
from gpustack.worker.backends.deeplink_bw150_manifest import model_tree_v1_digest
from hack.deeplink.test_bw150_role_start import data
from worker_role_runtime import ReviewedStagedPolicy,prepare_staged_role
from worker_sidecar_supervisor import ReviewedProgram

here=Path(__file__).resolve().parent
H="deeplink-bw150-local-staged-lab"

def payload(tmp_path,mp,role):
    mp.setattr(runtime_envs,"GPUSTACK_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY","CDI")
    mp.setattr(runtime_envs,"GPUSTACK_RUNTIME_DOCKER_CDI_SPECS_GENERATE",False)
    mp.setattr(os,"getgroups",lambda:[993])
    weights=tmp_path/"weights"
    weights.mkdir()
    (weights/"config.json").write_text("{}")
    (weights/"test.safetensors").write_bytes(b"CPU fixture not a model")
    stage=tmp_path/"stage"
    stage.mkdir(mode=0o700)
    pins=tuple(sorted((p.name,hashlib.sha256(p.read_bytes()).hexdigest()) for p in
                      (here/"pinned_plugin").iterdir()))
    pmanifest=hashlib.sha256(json.dumps(dict(pins),sort_keys=True,separators=(",",":")).encode()).hexdigest()
    script=here/"worker_dlslime_tcp_sidecar.py"
    program=ReviewedProgram(Path(sys.executable),script,hashlib.sha256(script.read_bytes()).hexdigest(),
                            "loopback-tcp",transport="loopback-tcp")
    model,member,peer,pair=data(role)
    native=resolve_native_bw150_role_start(model,member,peer,pair,role=role)
    member.restart_count=0
    member.group_id=f"{native.model_id}-{native.execution_id}"
    member.get_deployment_metadata=lambda worker_id:SimpleNamespace(name="staged-test",distributed=False)
    raw=native.model_dump(mode="json")
    artifact=raw["role_binding"]["artifact"]
    artifact.pop("native_lmcache_digest")
    artifact.update(model_tree_v1_digest=model_tree_v1_digest(weights),
                    role_program_digest="sha256:"+hashlib.sha256((here/"worker_model_entry.py").read_bytes()).hexdigest(),
                    sidecar_program_digest="sha256:"+program.script_sha256,
                    staged_plugin_manifest_digest="sha256:"+pmanifest)
    raw["ports"]={"api":raw["ports"]["api"]}
    launch=BW150RoleStartV1.model_validate(dict(inputs=raw,restart_count=member.restart_count or 0,
                           resolved_model_path=str(weights),transport_profile=H))
    member.ports=[launch.inputs.ports.api]
    member.named_ports={}
    member.port=launch.inputs.ports.api
    member.worker_ip="127.0.0.1"
    member.resolved_path=str(weights)
    binding=launch.inputs.role_binding
    policy=ReviewedStagedPolicy(True,artifact["image_config_digest"],artifact["role_program_digest"],
                               "b"*64,pins,os.getuid(),os.getgid(),program,993)
    return member,dict(policy=policy,start=launch,verified_image_id=artifact["image_config_digest"],
        verified_image_labels={"org.opencontainers.image.base.digest":artifact["base_manifest"].rsplit("@",1)[1]},
        configured_cdi_devices=frozenset({"hygon.com/dcu="+binding.device.gpu_uuid}),
        served_model="fixture",worker_metadata_name="staged-test",
        plugin_dir=here/"pinned_plugin",stage_dir=stage,
        source_generation=f"{binding.server_generation}/{launch.restart_count}",
        actual_inventory_generation=binding.server_generation)

@pytest.mark.parametrize("role",["prefill","decode"])
def test_actual_container_material_stays_nonroot_and_only_api(tmp_path,monkeypatch,role):
    member,kw=payload(tmp_path,monkeypatch,role)
    p=prepare_staged_role(**kw)
    assert p.native_identity==lifecycle.native_bw150_attempt_label(
           member.id,kw["start"].inputs.revision_id,
           kw["start"].inputs.execution_id,kw["start"].restart_count)
    c,=p.plan.containers
    assert c.execution.args[-2:]==[role,"/opt/deeplink/staged-role.json"]
    assert "--nixl-port" not in c.execution.args and "--lmcache-port" not in c.execution.args
    assert c.execution.capabilities.drop==["ALL"] and not c.execution.privileged
    actual=object.__new__(DockerDeployer)
    actual._materials={"HYGON_VISIBLE_DEVICES":DevicesMaterial(
        manufacturer=ManufacturerEnum.HYGON,cdi="hygon.com/dcu",runtime_values={"0":"0","1":"1"})}
    create=Mock(return_value=SimpleNamespace(id="unused"))
    actual._client=SimpleNamespace(containers=SimpleNamespace(create=create))
    actual._mutate_create_options=lambda opts:opts
    monkeypatch.setattr(actual,"_reuse_or_remove_container",Mock(return_value=None))
    monkeypatch.setattr(actual,"_get_image",Mock(return_value=kw["verified_image_id"]))
    monkeypatch.setattr(actual,"_upload_ephemeral_files",Mock())
    actual._create_containers(DockerWorkloadPlan(**vars(p.plan)),{},SimpleNamespace(id="unused"))
    opts=create.call_args.kwargs
    assert opts["user"]==f"{os.getuid()}:{os.getgid()}"
    assert opts["group_add"]==[os.getgid(),993]
    assert opts["device_requests"][0]["DeviceIDs"]==["hygon.com/dcu="+p.runtime.accelerator_id]
    with pytest.raises(ValueError,match="explicitly selected"):
        native_bw150_cdi_role_workload(kw["start"],image_id=kw["verified_image_id"],
            image_labels=kw["verified_image_labels"],configured_cdi_devices=kw["configured_cdi_devices"],
            served_model=kw["served_model"],workload_name=kw["worker_metadata_name"],listen_address="127.0.0.1")

def test_staged_server_start_is_explicit_and_no_stock_fallback(tmp_path,monkeypatch):
    member,kw=payload(tmp_path,monkeypatch,"prefill")
    launch=kw["start"]
    api=SimpleNamespace(read_native_bw150_start_v1=Mock(return_value=launch))
    manager=SimpleNamespace(_clientset=SimpleNamespace(model_instances=api),_worker_id=member.worker_id)
    stock=Mock()
    monkeypatch.setattr(lifecycle,"_local_plan",stock)
    with pytest.raises(ValueError,match="private staged Worker profile is disabled"):
        lifecycle._start(manager,member)
    candidate=Mock()
    manager._native_staged_local_profile=SimpleNamespace(start=candidate)
    lifecycle._start(manager,member)
    candidate.assert_called_once()
    stock.assert_not_called()

def test_exact_pins_fail_closed(tmp_path,monkeypatch):
    _,kw=payload(tmp_path,monkeypatch,"decode")
    with pytest.raises(ValueError,match="unreviewed staged"):
        prepare_staged_role(**{**kw,"verified_image_id":"sha256:"+"7"*64})
    with pytest.raises(ValueError,match="rendering group"):
        prepare_staged_role(**{**kw,"policy":replace(kw["policy"],render_gid=991)})
    raw=kw["start"].model_dump(mode="json")
    raw["inputs"]["role_binding"]["artifact"]["staged_plugin_manifest_digest"]="sha256:"+"7"*64
    with pytest.raises(ValueError,match="manifest differs"):
        prepare_staged_role(**{**kw,"start":BW150RoleStartV1.model_validate(raw)})


def test_default_off_and_exact_stop_reuses_original_lock(monkeypatch):
    import threading
    from gpustack.worker import serve_manager
    native_delete=Mock()
    monkeypatch.setattr(serve_manager,"delete_workload",native_delete)
    monkeypatch.setattr(serve_manager,"model_instance_legacy_stop",lambda _:None)
    monkeypatch.setattr(serve_manager,"get_model_instance_workloads",lambda _:None)
    member=SimpleNamespace(id=5,role="decode",restart_count=0,name="fixture",
        get_deployment_metadata=lambda _:SimpleNamespace(name="known"))
    stopped=Mock()
    manager=SimpleNamespace(_model_instance_start_lock=threading.Lock(),_model_lifecycle_locks={},
        _model_instance_by_instance_id={},_worker_id=1,_stop_container_log_persistence=Mock(),
        _is_provisioning=lambda _:False,_forget_stopped_model_instance=stopped,
        _native_staged_local_profile=SimpleNamespace(stop=Mock(return_value=False)))
    stop=serve_manager.ServeManager._stop_assigned_model_instance
    assert stop(manager,member,True,False) is False
    native_delete.assert_not_called();stopped.assert_not_called()
    manager._native_staged_local_profile.stop.return_value=True
    stop(manager,member,True,False)
    native_delete.assert_not_called();stopped.assert_called_once()
    manager._native_staged_local_profile=None
    stop(manager,member,True,False)
    native_delete.assert_called_once_with("known")

