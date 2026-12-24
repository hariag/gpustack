"""Private non-root CDI staged workload material and planning.

This module does not start containers, install an SDK, change host CDI, or
authorize a production endpoint. The separate sidecar owner must still verify
the reviewed SDK and active Worker placement before any runtime operation.
"""

import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import Annotated, Literal

from gpustack_runtime import envs as runtime_envs
from gpustack_runtime.deployer import (
    ContainerFile,
    ContainerMount,
    ContainerMountModeEnum,
    ContainerMountVolume,
    WorkloadPlan,
)
from pydantic import BaseModel, ConfigDict, StringConstraints

from gpustack.schemas.deeplink import Digest
from gpustack.schemas.deeplink_staged_host import BW150StagedRoleStartV1
from gpustack.worker.backends.deeplink_bw150 import (
    MANIFEST_PATH,
    MODEL_MOUNT,
    PREFLIGHT_PATH,
    _build_role_workload,
    verify_local_image_config,
)
from gpustack.worker.deeplink_bw150_identity import bw150_attempt_label
from gpustack.worker.backends.deeplink_bw150_manifest import model_tree_v1_digest

PLUGIN_MOUNT = "/opt/deeplink/staged-plugin"
STAGE_MOUNT = "/opt/deeplink/staged-kv"
ROLE_CONFIG = "/opt/deeplink/staged-role.json"
STAGED_PREFLIGHT = "/opt/deeplink/staged-bw150-preflight.py"
STAGED_MANIFEST = "/opt/deeplink/deeplink_bw150_manifest.py"
PLUGIN_NAMES = frozenset(
    {"kv_d_stage.py", "kv_p_stage.py", "kv_tensor.py", "kv_wire.py"}
)
RawDigest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class BW150VerifiedStagedInputs(BaseModel):
    """The immutable server-bound input JSON, separate from writable stage."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["bw150-local-staged-execution-inputs-v1"]
    local_candidate_config: Digest
    local_role_program_sha256: Digest
    model_tree_v1: Digest
    original_vendor_manifest: Digest
    parent_oci_config: Digest
    plugin_dir: str
    profile_digest: Digest
    reviewed_layout_sha256: RawDigest
    sdk_path: str
    sidecar_program: str
    sidecar_sha256: RawDigest
    staged_plugin_manifest_digest: Digest
    wire_model_fingerprint: RawDigest


def _canonical_digest(data) -> str:
    return (
        "sha256:"
        + hashlib.sha256(
            json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )


def staged_input_tree_digest(inputs: BW150VerifiedStagedInputs) -> str:
    return _canonical_digest(inputs.model_dump())


def _safe_dir(path: str) -> Path:
    root = Path(path)
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("staged directory must be canonical and local")
    meta = root.stat()
    if meta.st_uid not in (0, os.geteuid()) or meta.st_mode & 0o022:
        raise ValueError("unsafe staged material directory")
    return root


def _safe_file_digest(path: Path, maximum: int) -> str:
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("staged file must be canonical and local")
    fd = os.open(
        path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    )
    with os.fdopen(fd, "rb") as handle:
        meta = os.fstat(handle.fileno())
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_size > maximum
            or meta.st_uid not in (0, os.geteuid())
            or meta.st_mode & 0o022
        ):
            raise ValueError("unsafe staged material file")
        raw = handle.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError("staged material file too large")
    return hashlib.sha256(raw).hexdigest()


def staged_plugin_manifest_digest(plugin_dir: str) -> str:
    root = _safe_dir(plugin_dir)
    if {p.name for p in root.iterdir()} != PLUGIN_NAMES:
        raise ValueError("unexpected staged connector file set")
    return _canonical_digest(
        {name: _safe_file_digest(root / name, 128 * 1024) for name in PLUGIN_NAMES}
    )


def _overlap(a: Path, b: Path) -> bool:
    return a == b or a in b.parents or b in a.parents


def staged_bw150_cdi_role_workload(
    start: BW150StagedRoleStartV1,
    *,
    inputs: BW150VerifiedStagedInputs,
    image_id: str,
    image_labels: dict,
    configured_cdi_devices: frozenset[str],
    served_model: str,
    workload_name: str,
    stage_dir: str,
    source_generation: str,
    runtime_uid: int,
    runtime_gid: int,
    render_gid: int,
) -> WorkloadPlan:
    """Build only from a locked staged readback plus locally verified inputs."""
    if not isinstance(start, BW150StagedRoleStartV1):
        raise ValueError("staged CDI planner requires staged start inputs")
    binding, artifact = start.role_binding, start.role_binding.artifact
    if (
        not isinstance(inputs, BW150VerifiedStagedInputs)
        or staged_input_tree_digest(inputs) != artifact.input_tree_digest
        or inputs.profile_digest != artifact.profile_digest
        or inputs.local_candidate_config != artifact.image_config_digest
        or inputs.local_role_program_sha256 != artifact.role_program_digest
        or inputs.model_tree_v1 != artifact.model_tree_v1_digest
        or inputs.original_vendor_manifest != artifact.base_manifest.rsplit("@", 1)[1]
        or inputs.staged_plugin_manifest_digest
        != artifact.staged_plugin_manifest_digest
        or "sha256:" + inputs.sidecar_sha256 != artifact.sidecar_program_digest
    ):
        raise ValueError(
            "staged input tree does not match the server-reviewed artifact"
        )
    if (
        runtime_envs.GPUSTACK_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY != "CDI"
        or runtime_envs.GPUSTACK_RUNTIME_DOCKER_CDI_SPECS_GENERATE
        or "hygon.com/dcu=" + binding.device.gpu_uuid not in configured_cdi_devices
    ):
        raise ValueError("staged BW150 requires provisioned reviewed physical CDI")
    verify_local_image_config(binding, image_id, image_labels)
    if (
        image_labels.get("org.gpustack.experimental.dlslime.parent.config")
        != inputs.parent_oci_config
        or image_labels.get("org.gpustack.experimental.dlslime.profile")
        != "bw150-lab-v1"
    ):
        raise ValueError(
            "staged image parent/config labels do not match the reviewed input"
        )
    if (
        type(runtime_uid) is not int
        or runtime_uid <= 0
        or runtime_uid != os.geteuid()
        or type(runtime_gid) is not int
        or runtime_gid <= 0
        or runtime_gid != os.getegid()
        or type(render_gid) is not int
        or render_gid <= 0
        or render_gid not in os.getgroups()
    ):
        raise ValueError(
            "staged CDI role must use the reviewed non-root Worker identity"
        )
    stage = _safe_dir(stage_dir)
    meta = stage.stat()
    if (
        (meta.st_uid, meta.st_gid) != (runtime_uid, runtime_gid)
        or stat.S_IMODE(meta.st_mode) != 0o700
        or any(stage.iterdir())
    ):
        raise ValueError("staged attempt needs a fresh private 0700 stage")
    plugins = _safe_dir(inputs.plugin_dir)
    sdk = _safe_dir(inputs.sdk_path)
    sidecar = Path(inputs.sidecar_program)
    if (
        staged_plugin_manifest_digest(str(plugins))
        != artifact.staged_plugin_manifest_digest
    ):
        raise ValueError("staged connector manifest differs from reviewed artifact")
    if _safe_file_digest(sidecar, 1024 * 1024) != inputs.sidecar_sha256:
        raise ValueError("staged sidecar differs from reviewed artifact")
    model = Path(start.resolved_model_path)
    if (
        not model.is_absolute()
        or model.resolve(strict=True) != model
        or not model.is_dir()
    ):
        raise ValueError("staged model tree path must be canonical")
    if model_tree_v1_digest(model) != artifact.model_tree_v1_digest:
        raise ValueError("staged model tree differs from reviewed artifact")
    if any(
        _overlap(a, b)
        for a in (stage, plugins)
        for b in (model, sdk, sidecar, Path("/usr/local/hyhal").resolve())
    ) or _overlap(stage, plugins):
        raise ValueError("staged writable stage or plugins overlap another input")
    generation = f"{binding.server_generation}/{start.restart_count}"
    if (
        not isinstance(source_generation, str)
        or not re.fullmatch(
            re.escape(str(binding.server_generation)) + r"/(?:0|[1-9][0-9]*)",
            source_generation,
        )
        or (binding.role == "prefill" and source_generation != generation)
        or not re.fullmatch(r"[A-Za-z0-9_.:/+-]{1,128}", served_model)
        or not workload_name
    ):
        raise ValueError("invalid staged role identity or source generation")
    config = {
        "version": 1,
        "role": binding.role,
        "served_model": served_model,
        "api_port": start.ports.api,
        "tenant": "local-lab",
        "source_generation": source_generation,
        "model_fingerprint": inputs.wire_model_fingerprint,
    }
    plan = _build_role_workload(
        binding,
        name=workload_name,
        model_host_path=str(model),
        served_model=served_model,
        ports=start.ports,
        reviewed_model_digest=artifact.model_tree_v1_digest,
        listen_address="127.0.0.1",
        staged_config_path=ROLE_CONFIG,
    )
    plan.run_as_user = runtime_uid
    plan.run_as_group = runtime_gid
    plan.fs_group = render_gid
    (container,) = plan.containers
    paths = {PREFLIGHT_PATH: STAGED_PREFLIGHT, MANIFEST_PATH: STAGED_MANIFEST}
    if (
        container.execution.privileged
        or {f.path for f in container.files} != set(paths)
        or any(f.mode != 0o444 for f in container.files)
        or container.execution.args
        != [
            binding.device.gpu_uuid,
            binding.device.pci_bdf,
            artifact.role_program_digest,
            "-",
            artifact.model_tree_v1_digest,
            binding.role,
            ROLE_CONFIG,
        ]
    ):
        raise ValueError("staged CDI physical preflight boundary changed")
    container.files = [
        ContainerFile(path=paths[f.path], content=f.content, mode=f.mode)
        for f in container.files
    ]
    container.execution.command = ["/usr/local/bin/python3", STAGED_PREFLIGHT]
    container.mounts.extend(
        [
            ContainerMount(
                path=PLUGIN_MOUNT,
                mode=ContainerMountModeEnum.ROX,
                volume=ContainerMountVolume(host_path=str(plugins)),
            ),
            ContainerMount(
                path=STAGE_MOUNT,
                mode=(
                    ContainerMountModeEnum.RWX
                    if binding.role == "prefill"
                    else ContainerMountModeEnum.ROX
                ),
                volume=ContainerMountVolume(host_path=str(stage)),
            ),
        ]
    )
    container.files.append(
        ContainerFile(
            path=ROLE_CONFIG,
            content=json.dumps(config, separators=(",", ":")),
            mode=0o444,
        )
    )
    identity = bw150_attempt_label(
        start.model_instance_id,
        start.revision_id,
        start.execution_id,
        start.restart_count,
    )
    plan.labels = {
        **(plan.labels or {}),
        "gpustack.ai/deeplink-native-binding": identity,
        "gpustack.ai/native-backend": "deeplink-bw150-managed-stage-lab",
    }
    return plan
