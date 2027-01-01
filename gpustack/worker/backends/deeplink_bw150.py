"""Experimental local BW150 role launcher using the native GPUStack runtime.

The public staged deployment remains disabled until scheduling has a verified
binding. No registry pull, remote image manifest claim, or global CDI edits.
"""

from ipaddress import ip_address
from pathlib import Path, PurePosixPath

from gpustack_runtime import envs as runtime_envs
from gpustack_runtime.deployer import (
    Container,
    ContainerCapabilities,
    ContainerEnv,
    ContainerExecution,
    ContainerFile,
    ContainerMount,
    ContainerMountModeEnum,
    ContainerMountVolume,
    ContainerProfileEnum,
    ContainerResources,
    ContainerRestartPolicyEnum,
    WorkloadPlan,
)
from gpustack_runtime.deployer.__types__ import ContainerImagePullPolicyEnum
from gpustack.schemas.deeplink_local_launch import (
    BW150BoundRole,
    BW150RolePorts,
    BW150RoleStartV1,
)
from gpustack.schemas.deeplink_staged_host import (
    BW150StagedBoundRole,
    BW150StagedRolePorts,
)
from gpustack.worker.backends.deeplink_bw150_manifest import model_tree_v1_digest

ROLE_PROGRAM = "/opt/deeplink/role.py"
PREFLIGHT_PATH = "/gpustack/deeplink/bw150-preflight.py"
MANIFEST_PATH = "/gpustack/deeplink/deeplink_bw150_manifest.py"
MODEL_MOUNT = "/models/Qwen3-0.6B"
HYGON_RESOURCE = "hygon.com/devices"
# The selected role process must be the verified physical GPU, not merely
# the index supplied by the scheduler. This code runs inside the exact
# immutable launch image, before either LMCache daemon or vLLM starts.
PREFLIGHT = """import ctypes, hashlib, os, pwd, re, sys, uuid
expected_uuid, expected_bdf, expected_hash, expected_index, *args = sys.argv[1:]
with open('/opt/deeplink/role.py', 'rb') as f:
    if 'sha256:' + hashlib.sha256(f.read()).hexdigest() != expected_hash:
        raise RuntimeError('role program mismatch')
if expected_index == '-':
    # DTK requires the actual non-root identity to resolve via NSS. A numeric
    # OCI user alone is not enough and can surface as HSA/HIP init failure.
    try:
        pwd.getpwuid(os.geteuid())
    except KeyError as exc:
        raise RuntimeError(
            'BW150 CDI role UID lacks an NSS passwd identity; rebuild the reviewed image'
        ) from exc
    if not os.access('/dev/dri', os.X_OK):
        raise RuntimeError(
            'BW150 CDI DRM directory is not traversable; review CDI provisioning and daemon umask'
        )
    # CDI already exposed the selected device nodes. Do not apply the host
    # ordinal as a second mask to the container's reindexed visible device.
    from deeplink_bw150_manifest import model_tree_v1_digest
    model_digest, *args = args
    if model_tree_v1_digest('/models/Qwen3-0.6B') != model_digest:
        raise RuntimeError('reviewed model tree does not match read-only mount')
else:
    if os.environ.get('ROCR_VISIBLE_DEVICES') != expected_index:
        raise RuntimeError('incorrect ROCR device mask')
    # Privileged lab containers require the older host-ordinal mask.
    if 'HIP_VISIBLE_DEVICES' in os.environ:
        if os.environ['HIP_VISIBLE_DEVICES'] != expected_index:
            raise RuntimeError('incorrect HIP device mask')
        del os.environ['HIP_VISIBLE_DEVICES']
import torch
if torch.cuda.device_count() != 1:
    raise RuntimeError('BW150 role requires exactly one visible device')
props = torch.cuda.get_device_properties(0)
raw = uuid.UUID(str(props.uuid)).bytes.decode('ascii')
if not re.fullmatch(r'[0-9a-f]{16}', raw) or int(raw,16)==0:
    raise RuntimeError('unknown BW150 HIP UUID format')
hip = ctypes.CDLL('libamdhip64.so')
bus = ctypes.create_string_buffer(64)
if hip.hipDeviceGetPCIBusId(bus, len(bus), 0) != 0:
    raise RuntimeError('HIP PCI lookup failed')
if (f'GPU-{int(raw,16):x}' != expected_uuid
        or bus.value.decode().lower() != expected_bdf):
    raise RuntimeError('BW150 physical binding mismatch')
print('BW150_NATIVE_ROLE_PREFLIGHT_OK', flush=True)
os.execv('/usr/local/bin/python3', [
    '/usr/local/bin/python3', '/opt/deeplink/role.py', *args])
"""


def verify_local_image_config(
    binding: BW150BoundRole | BW150StagedBoundRole, image_id: str, labels: dict
):
    artifact = binding.artifact
    if (
        image_id != artifact.image_config_digest
        or labels.get("org.opencontainers.image.base.digest")
        != artifact.base_manifest.rsplit("@", 1)[1]
    ):
        raise ValueError("local runtime image does not match server-reviewed artifact")


def native_bw150_role_workload(
    binding: BW150BoundRole,
    *,
    name: str,
    model_host_path: str,
    served_model: str,
    ports: BW150RolePorts,
    allow_privileged_lab: bool = False,
) -> WorkloadPlan:
    if not allow_privileged_lab:
        raise ValueError("native BW150 Env-injection lab profile is disabled")
    if not name.startswith("dot-bw150-"):
        raise ValueError("native isolated role identity is missing")
    return _build_role_workload(
        binding,
        name=name,
        model_host_path=model_host_path,
        served_model=served_model,
        ports=ports,
        reviewed_model_digest=None,
        listen_address="127.0.0.1",
    )


def native_bw150_cdi_role_workload(
    start: BW150RoleStartV1,
    *,
    image_id: str,
    image_labels: dict,
    configured_cdi_devices: frozenset[str],
    served_model: str,
    workload_name: str,
    listen_address: str,
) -> WorkloadPlan:
    """Plan a minimal local CDI workload without changing Docker/Worker settings.

    The caller must supply the currently configured local daemon's validated
    CDI device IDs and local image inspection, never public deployment input.
    This planner does not register/start a container or generate global CDI.
    """
    if not isinstance(start, BW150RoleStartV1):
        raise ValueError("native CDI planner requires native start inputs")
    binding = start.inputs.role_binding
    if runtime_envs.GPUSTACK_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY != "CDI":
        raise ValueError("native BW150 requires the Docker CDI injection policy")
    if runtime_envs.GPUSTACK_RUNTIME_DOCKER_CDI_SPECS_GENERATE:
        raise ValueError(
            "native BW150 requires a provisioned, not auto-written, CDI spec"
        )
    cdi_id = "hygon.com/dcu=" + binding.device.gpu_uuid
    if cdi_id not in configured_cdi_devices:
        raise ValueError("reviewed BW150 physical UUID missing from configured CDI")
    verify_local_image_config(binding, image_id, image_labels)
    digest = binding.artifact.model_tree_v1_digest
    if digest is None:
        raise ValueError("native BW150 requires a reviewed model-tree v1 digest")
    if model_tree_v1_digest(start.resolved_model_path) != digest:
        raise ValueError("local BW150 model does not match the reviewed model tree")
    return _build_role_workload(
        binding,
        name=workload_name,
        model_host_path=start.resolved_model_path,
        served_model=served_model,
        ports=start.inputs.ports,
        reviewed_model_digest=digest,
        listen_address=str(ip_address(listen_address)),
    )


def _build_role_workload(
    binding: BW150BoundRole | BW150StagedBoundRole,
    *,
    name: str,
    model_host_path: str,
    served_model: str,
    ports: BW150RolePorts | BW150StagedRolePorts,
    reviewed_model_digest: str | None,
    listen_address: str,
    staged_config_path: str | None = None,
) -> WorkloadPlan:
    staged = isinstance(binding, BW150StagedBoundRole)
    if staged:
        if (
            not isinstance(ports, BW150StagedRolePorts)
            or staged_config_path != "/opt/deeplink/staged-role.json"
            or not reviewed_model_digest
            or listen_address != "127.0.0.1"
        ):
            raise ValueError("staged workload requires isolated reviewed CDI inputs")
    elif not isinstance(ports, BW150RolePorts) or staged_config_path is not None:
        raise ValueError("native workload cannot accept staged transport inputs")
    # Host paths are handed down by the GPUStack model-file manager, not a
    # public request. The lab supervisor serves only a local read-only model.
    path = PurePosixPath(model_host_path)
    if not path.is_absolute() or ".." in path.parts or str(path) == "/":
        raise ValueError("local model directory is not a valid managed path")
    if not served_model:
        raise ValueError("native isolated role identity is missing")
    cdi = reviewed_model_digest is not None
    resources = ContainerResources()
    resources[HYGON_RESOURCE] = (
        binding.device.gpu_uuid if cdi else str(binding.device.gpu_index)
    )
    resources["cpu"] = 6
    resources["memory"] = 30 * (1 << 30)
    execution = ContainerExecution(
        privileged=not cdi,
        capabilities=ContainerCapabilities(drop=["ALL"]) if cdi else None,
        command=["/usr/local/bin/python3", PREFLIGHT_PATH],
        args=[
            binding.device.gpu_uuid,
            binding.device.pci_bdf,
            binding.artifact.role_program_digest,
            "-" if cdi else str(binding.device.gpu_index),
            *([reviewed_model_digest] if cdi else []),
            binding.role,
            *(
                [staged_config_path]
                if staged
                else [
                    "--model",
                    MODEL_MOUNT,
                    "--served-model-name",
                    served_model,
                    "--host",
                    listen_address,
                    "--port",
                    str(ports.api),
                    "--nixl-host",
                    "127.0.0.1",
                    "--nixl-port",
                    str(ports.nixl),
                    "--lmcache-port",
                    str(ports.lmcache),
                    "--lmcache-http-port",
                    str(ports.lmcache_http),
                    "--ucx-device",
                    "lo",
                ]
            ),
        ],
    )
    env = {
        "LD_LIBRARY_PATH": (
            "/opt/hyhal/lib:/opt/hyhal/lib64:/opt/dtk/hsa/lib:/opt/dtk/dcc/gcvm/lib:"
            "/opt/dtk/hip/lib:/opt/dtk/llvm/lib:/opt/dtk/lib:/opt/dtk/lib64:"
            "/opt/dtk/dushmem/lib:/opt/dtk/opencl/lib:/opt/ucx/lib:/opt/mpi/lib:"
            "/opt/hwloc/lib:/usr/local/lib:/usr/local/lib64:"
            "/opt/dtk/.hyhal/rocm_smi/lib:/opt/dtk/.hyhal/hydm/lib"
        ),
        "ROCM_SMI_LIB_PATH": "/opt/hyhal/lib",
        "ROCM_HOME": "/opt/dtk/.hyhal",
    }
    files = [ContainerFile(path=PREFLIGHT_PATH, content=PREFLIGHT, mode=0o444)]
    if cdi:
        files.append(
            ContainerFile(
                path=MANIFEST_PATH,
                content=Path(__file__)
                .with_name(Path(MANIFEST_PATH).name)
                .read_text("utf-8"),
                mode=0o444,
            )
        )
    else:
        env["ROCR_VISIBLE_DEVICES"] = str(binding.device.gpu_index)
    return WorkloadPlan(
        name=name,
        host_network=True,
        host_ipc=False,
        shm_size=4 * (1 << 30),
        labels=(
            {"gpustack.ai/native-backend": "deeplink-bw150-cdi-v1"}
            if cdi
            else {"dot-deeplink-lab": "bw150-native-role"}
        ),
        containers=[
            Container(
                name="default",
                image=binding.artifact.image_config_digest,
                image_pull_policy=ContainerImagePullPolicyEnum.NEVER,
                profile=ContainerProfileEnum.RUN,
                restart_policy=ContainerRestartPolicyEnum.NEVER,
                execution=execution,
                envs=[ContainerEnv(name=k, value=v) for k, v in env.items()],
                resources=resources,
                files=files,
                mounts=[
                    ContainerMount(
                        path=MODEL_MOUNT,
                        mode=ContainerMountModeEnum.ROX,
                        volume=ContainerMountVolume(host_path=str(path)),
                    ),
                    ContainerMount(
                        path="/opt/hyhal",
                        mode=ContainerMountModeEnum.ROX,
                        volume=ContainerMountVolume(host_path="/usr/local/hyhal"),
                    ),
                ],
            )
        ],
        termination_grace_period_seconds=90,
    )
