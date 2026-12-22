"""Optional operator-installed, single-Worker staged launch ownership.

Construct under one private Worker lifespan only after local authorization.
No HTTP/CLI command execution, no stock fallback, no network address input.
"""
from dataclasses import dataclass
import os
from pathlib import Path

from gpustack.api.exceptions import HTTPException
from gpustack.schemas.models import ModelInstanceStateEnum as State
from gpustack_runtime import envs as runtime_envs
from gpustack_runtime.deployer import create_workload, delete_workload, get_workload
from gpustack_runtime.deployer.docker import DockerDeployer
from gpustack.utils.runtime import transform_workload_plan
from gpustack.worker import deeplink_bw150_worker as native

from worker_role_runtime import WorkerRoleOwner, prepare_staged_role
from worker_sidecar_supervisor import fixed_stage
from session_ledger import require

STAGED="deeplink-bw150-local-staged-lab"

@dataclass(frozen=True)
class LocalMaterial:
    policy: object
    plugin_dir: Path
    source_control: Path
    sink_control: Path
    source_stage: Path
    sink_stage: Path
    execution_id: str
    model_id: int
    revision_id: int
    worker_id: int
    worker_generation: str
    source_attempt: int
    sink_attempt: int


class NativeStagedLocalProfile:
    """Call only from normal ServeManager's existing per-instance lifecycle lock."""
    def __init__(self, material, *, healthy, drained):
        require(material.policy.enabled is True,"staged Worker launch is disabled")
        directories=[fixed_stage(p) for p in (material.source_control,material.sink_control,
                                               material.source_stage,material.sink_stage)]
        require(len(set(directories))==4 and all(a not in b.parents for a in directories for b in directories),
                "staged roles require separate private directories")
        self._m=material
        self._healthy,self._drained=healthy,drained
        self._owned={}

    def start(self, manager, current, start, meta):
        m=self._m
        i=start.inputs
        binding=i.role_binding
        source=binding.role=="prefill"
        require(start.transport_profile==STAGED and current.worker_ip=="127.0.0.1"
                and i.execution_id==m.execution_id and i.model_id==m.model_id
                and i.revision_id==m.revision_id and binding.worker_id==m.worker_id==manager._worker_id
                and str(binding.server_generation)==m.worker_generation
                and start.restart_count==(m.source_attempt if source else m.sink_attempt),
                "staged start is outside the reviewed local assignment")
        api=manager._clientset.model_instances
        attempt=start.restart_count
        key=(current.id,attempt)
        control=m.source_control if source else m.sink_control
        stage=m.source_stage if source else m.sink_stage

        def current_row():
            try:
                row=api.get(id=current.id,use_cache=False)
            except HTTPException:
                return None
            # Public DTO selects identity only; active authority comes separately
            # from the locked assigned-Worker proof and never from a missing field.
            if row.state not in (State.STARTING,State.RUNNING) or row.draining_since is not None:
                return None
            if not native.same_native_attempt(current,row.model_copy(update={"state":current.state}),manager._worker_id):
                return None
            return row

        def still_starting(_):
            row=current_row()
            return bool(row is not None and row.state==State.STARTING and native._same_start_inputs(
                start,api.read_native_bw150_start_v1(current.id,attempt)))

        require(runtime_envs.GPUSTACK_RUNTIME_DEPLOY.lower()=="docker","staged role requires Docker")
        deployer=DockerDeployer()
        require(deployer.is_supported() and deployer._client is not None,"staged CDI runtime unavailable")
        daemon=deployer._client
        devices=native._configured_hygon_cdi(native.os.environ[native.SPEC_ENV],daemon)
        image=daemon.images.get(binding.artifact.image_config_digest)
        prepared=prepare_staged_role(
            policy=m.policy,start=start,verified_image_id=image.id,
            verified_image_labels=image.labels or {},configured_cdi_devices=devices,
            served_model=current.model_name,worker_metadata_name=meta.name,
            plugin_dir=m.plugin_dir,stage_dir=stage,
            source_generation=f"{m.worker_generation}/{m.source_attempt}",
            actual_inventory_generation=m.worker_generation,
        )

        def create(plan):
            create_workload(transform_workload_plan(manager._config,plan))
            manager._start_container_log_persistence(current)

        def remove(name, identity):
            actual=get_workload(name)
            if actual is not None and (actual.labels or {}).get(native.OWNER_LABEL)==identity:
                delete_workload(name)

        def verified_running(role, status):
            row=current_row()
            if row is None or row.state!=State.RUNNING or not self._healthy(row,status):
                return False
            try:
                proof=api.read_native_bw150_staged_active(current.id,attempt,i.ports.api)
            except HTTPException:
                return False
            sealed=getattr(proof.pair,binding.role)
            return (proof.model_id==i.model_id and proof.revision_id==i.revision_id
                    and proof.execution_id==i.execution_id
                    and getattr(proof,f"{binding.role}_instance_id")==current.id
                    and sealed.role==binding.role and sealed.worker_id==binding.worker_id
                    and sealed.worker_uuid==binding.worker_uuid
                    and sealed.server_generation==binding.server_generation
                    and sealed.device==binding.device and sealed.artifact==binding.artifact)

        if key not in self._owned:
            require(get_workload(meta.name) is None,
                    "staged workload from an older Worker lifetime needs explicit reap")
            self._owned[key]=(control,WorkerRoleOwner(
                prepared,create_workload=create,get_workload=get_workload,remove_bound_workload=remove,
                matches_assignment=still_starting,verified_running=verified_running,
                engine_quiescent=lambda request:self._drained(current.id,attempt,request)))
        self._owned[key][1].start()

    def sidecar_for_running_attempt(self, instance_id, attempt):
        """Internal only; call through private same-Worker request coordinator."""
        entry=self._owned.get((instance_id,attempt))
        require(entry is not None,"staged role not owned by the current Worker")
        return entry[1].sidecar(entry[0],self._m.policy.sidecar_program)

    def role_stopped(self, instance_id, attempt):
        """Only a positive runtime observation can release a timed-out request."""
        entry=self._owned.get((instance_id,attempt))
        if entry is None:
            return False
        owner=entry[1]
        actual=get_workload(owner.role.plan.name)
        return actual is None

    def stop(self, instance_id, attempt):
        """None means not owned; False means ordinary teardown must await drain."""
        key=(instance_id,attempt)
        entry=self._owned.get(key)
        if entry is None:
            return None
        if not entry[1].stop():
            return False
        del self._owned[key]
        return True

def install_private_profile(manager, material, *, healthy, drained):
    """Explicit, process-local opt-in before the ordinary Worker event loop."""
    require(getattr(manager,"_native_staged_local_profile",None) is None,
            "a staged Worker lifetime is already installed")
    require(manager._worker_id==material.worker_id and material.source_attempt==0
            and material.sink_attempt==0,"lab requires reviewed first-attempt local roles")
    require(os.geteuid()==material.policy.runtime_uid and os.getegid()==material.policy.runtime_gid
            and os.geteuid()!=0,"lab requires the reviewed nonroot Worker identity")
    manager._native_staged_local_profile=NativeStagedLocalProfile(
        material,healthy=healthy,drained=drained,
    )
