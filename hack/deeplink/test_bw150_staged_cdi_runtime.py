"""The staged planner preserves physical CDI and private mount/preflight constraints."""

import hashlib
import json
import os

import pytest
from gpustack_runtime import envs as runtime_envs
from gpustack_runtime.deployer import ContainerMountModeEnum

from gpustack.schemas.deeplink_staged_host import (
    BW150StagedBoundRole,
    BW150StagedRolePorts,
    BW150StagedRoleStartV1,
    BW150StagedRuntimeArtifact,
)
from gpustack.worker.deeplink_bw150_identity import bw150_attempt_label
from gpustack.worker.backends.deeplink_bw150 import native_bw150_cdi_role_workload
from gpustack.worker.backends.deeplink_bw150_manifest import model_tree_v1_digest
from gpustack.worker.backends.deeplink_bw150_staged import (
    BW150VerifiedStagedInputs,
    PLUGIN_MOUNT,
    PLUGIN_NAMES,
    ROLE_CONFIG,
    STAGE_MOUNT,
    STAGED_MANIFEST,
    STAGED_PREFLIGHT,
    staged_bw150_cdi_role_workload,
    staged_input_tree_digest,
    staged_plugin_manifest_digest,
)
from hack.deeplink.test_bw150_role_start import data


def fixture(tmp_path, monkeypatch, role="prefill"):
    monkeypatch.setattr(
        runtime_envs, "GPUSTACK_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY", "CDI"
    )
    monkeypatch.setattr(
        runtime_envs, "GPUSTACK_RUNTIME_DOCKER_CDI_SPECS_GENERATE", False
    )
    monkeypatch.setattr(os, "getgroups", lambda: [993])
    _, _, _, native = data(role)
    bound = getattr(native, role)
    model = tmp_path / "model"
    plugins = tmp_path / "plugins"
    stage = tmp_path / "stage"
    sdk = tmp_path / "sdk"
    for directory in (model, plugins, stage, sdk):
        directory.mkdir(mode=0o700)
    # CI may run in a root container. The planned role is still non-root.
    if os.geteuid() == 0:
        os.chown(stage, 1000, 1000)
        monkeypatch.setattr(os, "geteuid", lambda: 1000)
        monkeypatch.setattr(os, "getegid", lambda: 1000)
    (model / "config.json").write_text("{}")
    (model / "test.safetensors").write_bytes(b"dummy-weights")
    for name in PLUGIN_NAMES:
        (plugins / name).write_text("# fixture " + name)
        (plugins / name).chmod(0o600)
    sidecar = tmp_path / "sidecar.py"
    sidecar.write_text("# fixture sidecar")
    sidecar.chmod(0o600)
    d = "sha256:" + "a" * 64
    inputs = BW150VerifiedStagedInputs(
        kind="bw150-local-staged-execution-inputs-v1",
        local_candidate_config=d,
        local_role_program_sha256=d,
        model_tree_v1=model_tree_v1_digest(model),
        original_vendor_manifest=bound.artifact.base_manifest.rsplit("@", 1)[1],
        parent_oci_config="sha256:" + "b" * 64,
        plugin_dir=str(plugins),
        profile_digest=bound.artifact.profile_digest,
        reviewed_layout_sha256="c" * 64,
        sdk_path=str(sdk),
        sidecar_program=str(sidecar),
        sidecar_sha256=hashlib.sha256(sidecar.read_bytes()).hexdigest(),
        staged_plugin_manifest_digest=staged_plugin_manifest_digest(str(plugins)),
        wire_model_fingerprint="d" * 64,
    )
    artifact = BW150StagedRuntimeArtifact(
        transport="dlslime-staged-host",
        profile_digest=inputs.profile_digest,
        base_manifest=bound.artifact.base_manifest,
        image_config_digest=inputs.local_candidate_config,
        role_program_digest=inputs.local_role_program_sha256,
        staged_plugin_manifest_digest=inputs.staged_plugin_manifest_digest,
        sidecar_program_digest="sha256:" + inputs.sidecar_sha256,
        input_tree_digest=staged_input_tree_digest(inputs),
        model_tree_v1_digest=inputs.model_tree_v1,
    )
    binding = BW150StagedBoundRole.model_validate(
        bound.model_dump()
        | {"artifact": artifact.model_dump(), "minimum_vram_bytes": 512}
    )
    start = BW150StagedRoleStartV1(
        model_id=4,
        revision_id=7,
        model_instance_id=25,
        execution_id="exec-1",
        restart_count=2,
        role_binding=binding,
        ports=BW150StagedRolePorts(api=30000),
        resolved_model_path=str(model),
        accelerator="BW150",
        runtime="dcu",
        transport="dlslime-staged-host",
    )
    kwargs = dict(
        inputs=inputs,
        image_id=artifact.image_config_digest,
        image_labels={
            "org.opencontainers.image.base.digest": inputs.original_vendor_manifest,
            "org.gpustack.experimental.dlslime.parent.config": inputs.parent_oci_config,
            "org.gpustack.experimental.dlslime.profile": "bw150-lab-v1",
        },
        configured_cdi_devices=frozenset({"hygon.com/dcu=" + binding.device.gpu_uuid}),
        served_model="fixture",
        workload_name="managed-instance-abc",
        stage_dir=str(stage),
        source_generation=f"{binding.server_generation}/2",
        runtime_uid=os.geteuid(),
        runtime_gid=os.getegid(),
        render_gid=993,
    )
    return start, kwargs


@pytest.mark.parametrize("role", ["prefill", "decode"])
def test_staged_plan_matches_real_cdi_preflight_and_modes(tmp_path, monkeypatch, role):
    start, kwargs = fixture(tmp_path, monkeypatch, role)
    plan = staged_bw150_cdi_role_workload(start, **kwargs)
    binding = start.role_binding
    (container,) = plan.containers
    assert plan.run_as_user > 0 and plan.run_as_group > 0 and plan.fs_group == 993
    assert container.resources["hygon.com/devices"] == binding.device.gpu_uuid
    assert (
        container.execution.privileged is False
        and container.execution.capabilities.drop == ["ALL"]
    )
    assert container.execution.command == ["/usr/local/bin/python3", STAGED_PREFLIGHT]
    assert container.execution.args == [
        binding.device.gpu_uuid,
        binding.device.pci_bdf,
        binding.artifact.role_program_digest,
        "-",
        binding.artifact.model_tree_v1_digest,
        role,
        ROLE_CONFIG,
    ]
    files = {file.path: file for file in container.files}
    assert set(files) == {STAGED_PREFLIGHT, STAGED_MANIFEST, ROLE_CONFIG}
    assert all(file.mode == 0o444 for file in files.values())
    assert "BW150_NATIVE_ROLE_PREFLIGHT_OK" in files[STAGED_PREFLIGHT].content
    config = json.loads(files[ROLE_CONFIG].content)
    assert config == {
        "version": 1,
        "role": role,
        "served_model": "fixture",
        "api_port": 30000,
        "tenant": "local-lab",
        "source_generation": kwargs["source_generation"],
        "model_fingerprint": kwargs["inputs"].wire_model_fingerprint,
    }
    mounts = {mount.path: mount for mount in container.mounts}
    assert mounts[PLUGIN_MOUNT].mode == ContainerMountModeEnum.ROX
    assert mounts[STAGE_MOUNT].mode == (
        ContainerMountModeEnum.RWX if role == "prefill" else ContainerMountModeEnum.ROX
    )
    assert mounts["/models/Qwen3-0.6B"].mode == ContainerMountModeEnum.ROX
    assert plan.labels["gpustack.ai/deeplink-native-binding"] == bw150_attempt_label(
        25, 7, "exec-1", 2
    )
    assert all(
        env.name not in ("ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES")
        for env in container.envs
    )
    assert str(container.image_pull_policy) == "Never"
    from gpustack_runtime.deployer.docker import DockerWorkloadPlan

    DockerWorkloadPlan(**plan.__dict__).validate_and_default()

    with pytest.raises(ValueError):
        native_bw150_cdi_role_workload(
            start,
            image_id=kwargs["image_id"],
            image_labels=kwargs["image_labels"],
            configured_cdi_devices=kwargs["configured_cdi_devices"],
            served_model="fixture",
            workload_name="wrong",
            listen_address="127.0.0.1",
        )


def _change_staged_material_or_scope(case, start, kwargs):
    from pathlib import Path

    plugs = Path(kwargs["inputs"].plugin_dir)
    stage = Path(kwargs["stage_dir"])
    if case == "plugin-bytes":
        (plugs / "kv_wire.py").write_text("changed")
    elif case == "plugin-extra":
        (plugs / "extra.py").write_text("unexpected")
    elif case == "plugin-mode":
        (plugs / "kv_wire.py").chmod(0o666)
    elif case == "plugin-link":
        (plugs / "kv_wire.py").unlink()
        (plugs / "kv_wire.py").symlink_to(plugs / "kv_tensor.py")
    elif case == "sidecar":
        Path(kwargs["inputs"].sidecar_program).write_text("changed")
    elif case == "model-tree":
        (Path(start.resolved_model_path) / "test.safetensors").write_bytes(b"changed")
    elif case == "stage-mode":
        stage.chmod(0o755)
    elif case == "stage-nonempty":
        (stage / "stale").write_text("bad")
    elif case == "stage-alias":
        stage.rmdir()
        stage.symlink_to(plugs, target_is_directory=True)
    elif case == "root":
        kwargs["runtime_uid"] = 0
    elif case == "render":
        kwargs["render_gid"] = 999
    elif case == "source-generation":
        kwargs["source_generation"] = f"{start.role_binding.server_generation}/3"
    elif case == "served-model":
        kwargs["served_model"] = "bad;string"
    else:
        raise AssertionError(f"unhandled case: {case}")


@pytest.mark.parametrize(
    "case",
    [
        "env-policy",
        "autowrite",
        "wrong-device",
        "image",
        "base",
        "parent",
        "profile-label",
        "material",
        "plugin-bytes",
        "plugin-extra",
        "plugin-mode",
        "plugin-link",
        "sidecar",
        "model-tree",
        "stage-mode",
        "stage-nonempty",
        "stage-alias",
        "root",
        "render",
        "source-generation",
        "served-model",
    ],
)
def test_staged_plan_rejects_material_or_scope_change(tmp_path, monkeypatch, case):
    start, kwargs = fixture(tmp_path, monkeypatch)
    if case == "env-policy":
        monkeypatch.setattr(
            runtime_envs, "GPUSTACK_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY", "Env"
        )
    elif case == "autowrite":
        monkeypatch.setattr(
            runtime_envs, "GPUSTACK_RUNTIME_DOCKER_CDI_SPECS_GENERATE", True
        )
    elif case == "wrong-device":
        kwargs["configured_cdi_devices"] = frozenset({"hygon.com/dcu=GPU-bc"})
    elif case == "image":
        kwargs["image_id"] = "sha256:" + "0" * 64
    elif case == "base":
        kwargs["image_labels"]["org.opencontainers.image.base.digest"] = (
            "sha256:" + "0" * 64
        )
    elif case == "parent":
        kwargs["image_labels"]["org.gpustack.experimental.dlslime.parent.config"] = (
            "sha256:" + "0" * 64
        )
    elif case == "profile-label":
        kwargs["image_labels"]["org.gpustack.experimental.dlslime.profile"] = "native"
    elif case == "material":
        kwargs["inputs"] = kwargs["inputs"].model_copy(
            update={"wire_model_fingerprint": "f" * 64}
        )
    else:
        _change_staged_material_or_scope(case, start, kwargs)
    with pytest.raises(ValueError):
        staged_bw150_cdi_role_workload(start, **kwargs)


def test_actual_docker_builder_maps_staged_nonroot_and_cdi(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from gpustack_runtime.deployer.docker import DockerDeployer, DockerWorkloadPlan
    from hack.deeplink.test_bw150_cdi_runtime import DevicesMaterial, ManufacturerEnum

    start, kwargs = fixture(tmp_path, monkeypatch)
    plan = staged_bw150_cdi_role_workload(start, **kwargs)
    deployer = object.__new__(DockerDeployer)
    deployer._materials = {
        "HYGON_VISIBLE_DEVICES": DevicesMaterial(
            manufacturer=ManufacturerEnum.HYGON,
            cdi="hygon.com/dcu",
            runtime_values={"0": "0", "1": "1"},
        )
    }
    create = Mock(return_value=SimpleNamespace(id="fake-run"))
    deployer._client = SimpleNamespace(containers=SimpleNamespace(create=create))
    deployer._mutate_create_options = lambda options: options
    monkeypatch.setattr(deployer, "_reuse_or_remove_container", Mock(return_value=None))
    monkeypatch.setattr(deployer, "_get_image", Mock(return_value=kwargs["image_id"]))
    monkeypatch.setattr(deployer, "_upload_ephemeral_files", Mock())
    _, running = deployer._create_containers(
        DockerWorkloadPlan(**vars(plan)), {}, SimpleNamespace(id="pause")
    )
    assert len(running) == 1
    options = create.call_args.kwargs
    assert options["user"] == f"{plan.run_as_user}:{plan.run_as_group}"
    assert options["group_add"] == [plan.run_as_group, plan.fs_group]
    assert options["privileged"] is False and options["cap_drop"] == ["ALL"]
    assert not options.get("devices")
    assert options["device_requests"] == [
        {
            "Driver": "cdi",
            "Count": 0,
            "DeviceIDs": ["hygon.com/dcu=" + start.role_binding.device.gpu_uuid],
            "Capabilities": [],
            "Options": {},
        }
    ]
    mounts = {m["Target"]: m for m in options["mounts"]}
    assert mounts["/models/Qwen3-0.6B"]["ReadOnly"]
    assert mounts[PLUGIN_MOUNT]["ReadOnly"]
    assert not mounts[STAGE_MOUNT]["ReadOnly"]
