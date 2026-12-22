"""An opt-in staged role plan and ownership adapter around the existing local Worker.

Nothing calls these functions from product startup. The only supported layout
is the reviewed single-tenant, single-GPU-per-role BW150 experiment.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from gpustack_runtime.deployer import (
    ContainerFile,ContainerMount,ContainerMountModeEnum,ContainerMountVolume,
)
from gpustack.worker.backends.deeplink_bw150 import (
    MANIFEST_PATH,MODEL_MOUNT,PREFLIGHT_PATH,native_bw150_cdi_role_workload,
)
from gpustack.worker.deeplink_bw150_worker import OWNER_LABEL

from worker_model_entry import PLUGIN_MOUNT,ROLE_CONFIG,STAGE_MOUNT,engine_argv
from worker_sidecar_supervisor import RoleRuntime,RoleSupervisor,fixed_stage
from session_ledger import Role,Worker,require

_PROFILE="gpustack.ai/deeplink-staged-local-profile"
_VALUE="bw150-lab-v1"
_PLUGIN_NAMES=frozenset({"kv_p_stage.py","kv_d_stage.py","kv_tensor.py","kv_wire.py"})
STAGED_PREFLIGHT="/opt/deeplink/staged-bw150-preflight.py"
STAGED_MANIFEST="/opt/deeplink/deeplink_bw150_manifest.py"
_SHA=re.compile(r"[a-f0-9]{64}\Z")


@dataclass(frozen=True)
class ReviewedStagedPolicy:
    enabled: bool=False
    image_config_digest: str=""
    role_program_digest: str=""
    model_fingerprint: str=""
    plugin_sha256: tuple[tuple[str,str],...]=()
    runtime_uid: int | None=None
    runtime_gid: int | None=None


def _only_reviewed_plugins(plugin_dir, pins):
    root=Path(plugin_dir)
    require(root.is_absolute() and root.resolve()==root and root.is_dir(),"unvetted connector directory")
    expected=dict(pins)
    require(len(pins)==len(_PLUGIN_NAMES) and set(expected)==_PLUGIN_NAMES
            and {p.name for p in root.iterdir()}==_PLUGIN_NAMES,"unexpected connector file set")
    for name,digest in expected.items():
        path=root/name
        require(type(digest) is str and _SHA.fullmatch(digest) and path.is_file()
                and path.resolve()==path and path.stat().st_size<128*1024
                and sha256(path.read_bytes()).hexdigest()==digest,"connector bytes differ from reviewed pin")
    return root


def launch_identity(start):
    row=start.inputs
    return f"{row.model_instance_id}:{row.revision_id}:{row.execution_id}:{start.restart_count}"


@dataclass(frozen=True)
class PreparedRole:
    native_identity: str
    runtime: RoleRuntime
    stage: Path
    plan: object


def prepare_staged_role(*,policy,start,verified_image_id,verified_image_labels,configured_cdi_devices,
                        served_model,worker_metadata_name,plugin_dir,stage_dir,
                        source_generation,actual_inventory_generation):
    """Build from the authenticated native Server STARTING readback and local CDI tooling."""
    require(type(policy.enabled) is bool and policy.enabled,"private staged role profile is disabled")
    binding=start.inputs.role_binding
    artifact=binding.artifact
    require(artifact.image_config_digest==policy.image_config_digest==verified_image_id
            and artifact.role_program_digest==policy.role_program_digest
            and type(policy.model_fingerprint) is str and _SHA.fullmatch(policy.model_fingerprint),
            "unreviewed staged role artifact")
    stage=fixed_stage(stage_dir)
    stage_stat=stage.stat()
    require(type(policy.runtime_uid) is int and type(policy.runtime_gid) is int
            and (policy.runtime_uid,policy.runtime_gid)==(stage_stat.st_uid,stage_stat.st_gid),
            "reviewed container identity does not own the private stage")
    plugins=_only_reviewed_plugins(plugin_dir,policy.plugin_sha256)
    require(plugins!=stage and plugins not in stage.parents and stage not in plugins.parents,
            "connector bundle and writable stage must be separate")
    source=binding.role=="prefill"
    # The pinned 8e883167 engine plugins use the reserved local-lab tenant
    # by design; do not advertise this profile as multi-tenant.
    config={"version":1,"role":binding.role,"served_model":served_model,"api_port":start.inputs.ports.api,
            "tenant":"local-lab","source_generation":source_generation,"model_fingerprint":policy.model_fingerprint}
    engine_argv(binding.role,config)
    plan=native_bw150_cdi_role_workload(
        start,image_id=verified_image_id,image_labels=verified_image_labels,
        configured_cdi_devices=configured_cdi_devices,served_model=served_model,
        workload_name=worker_metadata_name,listen_address="127.0.0.1",
    )
    container,=plan.containers
    plan.run_as_user=policy.runtime_uid
    plan.run_as_group=policy.runtime_gid
    # Keep stock physical-device/tree preflight; replace only the arguments
    # after the verified role, because this separately reviewed image uses
    # worker_model_entry.py at the normal immutable role.py program path.
    require(container.execution.args[:6]==[
        binding.device.gpu_uuid,binding.device.pci_bdf,policy.role_program_digest,
        "-",artifact.model_tree_v1_digest,binding.role,
    ] and not container.execution.privileged,"native CDI boundary changed")
    require(any(m.path==MODEL_MOUNT and m.mode==ContainerMountModeEnum.ROX for m in container.mounts),
            "immutable model mount missing")
    mount_sources=[Path(m.volume.host_path).resolve() for m in container.mounts if m.volume.host_path]
    require(all(src!=stage and stage not in src.parents and src not in stage.parents
                and plugins!=src and plugins not in src.parents and src not in plugins.parents
                for src in mount_sources),"experimental mount overlaps existing workload")
    # The stock image can have /gpustack root:root 0700. Do not alter it or
    # attempt a privileged read. Only the separately reviewed staged program
    # uses these different paths under the already traversable artifact root.
    paths={PREFLIGHT_PATH:STAGED_PREFLIGHT,MANIFEST_PATH:STAGED_MANIFEST}
    require(container.execution.command==["/usr/local/bin/python3",PREFLIGHT_PATH]
            and len(container.files)==len(paths)
            and {f.path for f in container.files}==set(paths)
            and all(f.mode==0o444 for f in container.files),
            "native immutable preflight material changed")
    container.files=[
        ContainerFile(path=paths[f.path],content=f.content,mode=f.mode) for f in container.files
    ]
    container.execution.command=["/usr/local/bin/python3",STAGED_PREFLIGHT]
    container.execution.args=container.execution.args[:6]+[ROLE_CONFIG]
    container.mounts.extend([
        ContainerMount(path=PLUGIN_MOUNT,mode=ContainerMountModeEnum.ROX,
                       volume=ContainerMountVolume(host_path=str(plugins))),
        ContainerMount(path=STAGE_MOUNT,
                       mode=ContainerMountModeEnum.RWX if source else ContainerMountModeEnum.ROX,
                       volume=ContainerMountVolume(host_path=str(stage))),
    ])
    container.files.append(ContainerFile(
        path=ROLE_CONFIG,content=json.dumps(config,separators=(",",":")),mode=0o444,
    ))
    identity=launch_identity(start)
    plan.labels={**(plan.labels or {}),OWNER_LABEL:identity,_PROFILE:_VALUE,
                 "gpustack.ai/native-backend":"deeplink-bw150-managed-stage-lab"}
    base_generation=str(actual_inventory_generation)
    require(base_generation==str(binding.server_generation),"stale Worker inventory generation")
    role_generation=f"{base_generation}/{start.restart_count}"
    require(not source or source_generation==role_generation,"source generation is not this native launch")
    stamp=RoleRuntime(Worker(Role.SOURCE if source else Role.SINK,str(binding.worker_id),
                             str(start.inputs.model_instance_id),role_generation,
                             f"{start.inputs.model_id}/{start.inputs.revision_id}/{start.inputs.execution_id}",
                             verified_image_id.removeprefix("sha256:")),
                      worker_metadata_name,artifact.model_tree_v1_digest.removeprefix("sha256:"),
                      binding.device.gpu_uuid)
    stamp.assignment.validate()
    return PreparedRole(identity,stamp,stage,plan)


class WorkerRoleOwner:
    """Use within the ordinary Worker manager's per-instance lifecycle lock.

    create/get/remove are the configured Worker runtime operations, not
    caller-controlled. matches_assignment and verified_running are obtained
    from Worker native start re-read and actual managed workload/readiness.
    Never expose these methods as an API. Removal callback must use the same
    deployment metadata and atomically guard identity in the manager lock.
    """
    def __init__(self,prepared,*,create_workload,get_workload,remove_bound_workload,
                 matches_assignment,verified_running,engine_quiescent):
        self.role=prepared
        self._create,self._get,self._remove=create_workload,get_workload,remove_bound_workload
        self._matches,self._running,self._drained=matches_assignment,verified_running,engine_quiescent
        self._sidecar=None
        self._stopping=False

    def _owned(self,status):
        labels=getattr(status,"labels",None) or {}
        return (getattr(status,"name",None)==self.role.plan.name
                and labels.get(OWNER_LABEL)==self.role.native_identity and labels.get(_PROFILE)==_VALUE)

    def start(self):
        require(not self._stopping and self._matches(self.role),"stale native launch assignment")
        old=self._get(self.role.plan.name)
        if old is not None:
            require(self._owned(old),"another runtime owns this model workload name")
            return
        self._create(self.role.plan)

    def _current(self):
        if self._stopping:
            return None
        actual=self._get(self.role.plan.name)
        if actual is not None and self._owned(actual) and self._running(self.role,actual):
            return self.role.runtime
        return None

    def sidecar(self,control_dir,reviewed_program):
        require(self._current()==self.role.runtime,"actual managed model role is not verified RUNNING")
        if self._sidecar is None:
            self._sidecar=RoleSupervisor(control_dir,self.role.stage,self.role.runtime,reviewed_program,
                                         self._current,self._drained)
        return self._sidecar

    def stop(self):
        self._stopping=True
        # Stop current child and revoke issuance; do not discard packet while
        # either the normal workload or its in-flight request still uses it.
        if self._sidecar:
            self._sidecar.close()
        actual=self._get(self.role.plan.name)
        if actual is not None and self._owned(actual):
            self._remove(self.role.plan.name,self.role.native_identity)
        actual=self._get(self.role.plan.name)
        if actual is not None and self._owned(actual):
            return False
        return not self._sidecar or self._sidecar.close()==[]
