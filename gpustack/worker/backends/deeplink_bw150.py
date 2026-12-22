"""Experimental local BW150 role launcher using the native GPUStack runtime.

The public staged deployment remains disabled until scheduling has a verified
binding. No registry pull, remote image manifest claim, or global CDI edits.
"""

from pathlib import PurePosixPath
from gpustack_runtime.deployer import (
    Container,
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
from gpustack.schemas.deeplink_local_launch import BW150BoundRole, BW150RolePorts

ROLE_PROGRAM = "/opt/deeplink/role.py"
PREFLIGHT_PATH = "/gpustack/deeplink/bw150-preflight.py"
# The selected role process must be the verified physical GPU, not merely
# the index supplied by the scheduler. This code runs inside the exact
# immutable launch image, before either LMCache daemon or vLLM starts.
PREFLIGHT = """import ctypes, hashlib, os, re, sys, uuid
expected_uuid, expected_bdf, expected_hash, expected_index, *args = sys.argv[1:]
with open('/opt/deeplink/role.py', 'rb') as f:
    if 'sha256:' + hashlib.sha256(f.read()).hexdigest() != expected_hash:
        raise RuntimeError('role program mismatch')
if os.environ.get('ROCR_VISIBLE_DEVICES') != expected_index:
    raise RuntimeError('incorrect ROCR device mask')
# The GPUStack runtime sets HIP_VISIBLE_DEVICES to the host ordinal for
# privileged Hygon containers. ROCr already restricts/reindexes the device;
# a second host-ordinal filter after ROCr may hide the selected card.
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


def verify_local_image_config(binding: BW150BoundRole, image_id: str, labels: dict):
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
    # Host paths are handed down by the GPUStack model-file manager, not a
    # public request. The lab supervisor serves only a local read-only model.
    path = PurePosixPath(model_host_path)
    if not path.is_absolute() or ".." in path.parts or str(path) == "/":
        raise ValueError("local model directory is not a valid managed path")
    if not name.startswith("dot-bw150-") or not served_model:
        raise ValueError("native isolated role identity is missing")
    target = "/models/Qwen3-0.6B"
    resources = ContainerResources()
    resources["hygon.com/devices"] = str(binding.device.gpu_index)
    resources["cpu"] = 6
    resources["memory"] = 30 * (1 << 30)
    execution = ContainerExecution(
        privileged=True,
        command=["/usr/local/bin/python3", PREFLIGHT_PATH],
        args=[
            binding.device.gpu_uuid,
            binding.device.pci_bdf,
            binding.artifact.role_program_digest,
            str(binding.device.gpu_index),
            binding.role,
            "--model",
            target,
            "--served-model-name",
            served_model,
            "--host",
            "127.0.0.1",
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
        ],
    )
    env = {
        "ROCR_VISIBLE_DEVICES": str(binding.device.gpu_index),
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
    return WorkloadPlan(
        name=name,
        host_network=True,
        host_ipc=False,
        shm_size=4 * (1 << 30),
        labels={"dot-deeplink-lab": "bw150-native-role"},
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
                files=[
                    ContainerFile(path=PREFLIGHT_PATH, content=PREFLIGHT, mode=0o444)
                ],
                mounts=[
                    ContainerMount(
                        path=target,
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
