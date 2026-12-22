from gpustack_runtime import envs as runtime_envs
from gpustack_runtime.deployer.__types__ import ContainerMountModeEnum, DevicesMaterial
from gpustack_runtime.deployer.docker import DockerDeployer
from gpustack_runtime.detector import ManufacturerEnum
import pytest

from gpustack.schemas.deeplink_local_launch import BW150RoleStartV1
from gpustack.server.pd.deeplink_role_start import resolve_native_bw150_role_start
from gpustack.worker.backends.deeplink_bw150 import (
    MANIFEST_PATH,
    MODEL_MOUNT,
    native_bw150_cdi_role_workload,
)
from gpustack.worker.backends.deeplink_bw150_manifest import model_tree_v1_digest
from hack.deeplink.test_bw150_role_start import data


def fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(
        runtime_envs, "GPUSTACK_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY", "CDI"
    )
    monkeypatch.setattr(
        runtime_envs, "GPUSTACK_RUNTIME_DOCKER_CDI_SPECS_GENERATE", False
    )
    model, member, peer, pair = data("decode")
    inputs = resolve_native_bw150_role_start(model, member, peer, pair, role="decode")
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "test.safetensors").write_bytes(b"dummy-weights")
    artifact = inputs.role_binding.artifact.model_copy(
        update={"model_tree_v1_digest": model_tree_v1_digest(tmp_path)}
    )
    binding = inputs.role_binding.model_copy(update={"artifact": artifact})
    start = BW150RoleStartV1(
        inputs=inputs.model_copy(update={"role_binding": binding}),
        restart_count=2,
        resolved_model_path=str(tmp_path),
    )
    params = {
        "image_id": artifact.image_config_digest,
        "image_labels": {
            "org.opencontainers.image.base.digest": artifact.base_manifest.rsplit(
                "@", 1
            )[1]
        },
        "configured_cdi_devices": frozenset(
            {"hygon.com/dcu=" + binding.device.gpu_uuid}
        ),
        "served_model": "fixture",
        "workload_name": "managed-instance-abc",
        "listen_address": "127.0.0.1",
    }
    return start, params


def test_plan_has_single_physical_cdi_device_and_read_only_model(tmp_path, monkeypatch):
    start, params = fixture(tmp_path, monkeypatch)
    plan = native_bw150_cdi_role_workload(start, **params)
    c = plan.containers[0]
    device = start.inputs.role_binding.device.gpu_uuid
    assert plan.name == params["workload_name"]
    assert c.resources["hygon.com/devices"] == device
    assert c.execution.privileged is False and c.execution.capabilities.drop == ["ALL"]
    assert all(
        e.name not in {"ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES"} for e in c.envs
    )
    assert c.execution.args[3:6] == [
        "-",
        start.inputs.role_binding.artifact.model_tree_v1_digest,
        "decode",
    ]
    assert (
        c.mounts[0].path == MODEL_MOUNT
        and c.mounts[0].mode == ContainerMountModeEnum.ROX
    )
    assert any(f.path == MANIFEST_PATH for f in c.files)
    assert c.image == params["image_id"] and str(c.image_pull_policy) == "Never"
    # Check the locked runtime's actual mapper accepts this resource UUID.
    material = DevicesMaterial(
        manufacturer=ManufacturerEnum.HYGON,
        cdi="hygon.com/dcu",
        runtime_values={"0": "0", "1": "1"},
    )
    deployer = object.__new__(DockerDeployer)
    deployer._materials = {"HYGON_VISIBLE_DEVICES": material}
    assert deployer.map_runtime_visible_devices(
        "HYGON_VISIBLE_DEVICES", [device], "cdi"
    ) == ["hygon.com/dcu=" + device]


@pytest.mark.parametrize(
    "case", ["env-policy", "autowrite", "wrong-device", "image", "tree"]
)
def test_cdi_refuses_unsupported_or_unreviewed_inputs(tmp_path, monkeypatch, case):
    start, params = fixture(tmp_path, monkeypatch)
    if case == "env-policy":
        monkeypatch.setattr(
            runtime_envs, "GPUSTACK_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY", "Env"
        )
    elif case == "autowrite":
        monkeypatch.setattr(
            runtime_envs, "GPUSTACK_RUNTIME_DOCKER_CDI_SPECS_GENERATE", True
        )
    elif case == "wrong-device":
        params["configured_cdi_devices"] = frozenset({"hygon.com/dcu=GPU-bc"})
    elif case == "image":
        params["image_id"] = "sha256:" + "0" * 64
    elif case == "tree":
        (tmp_path / "test.safetensors").write_bytes(b"changed")
    with pytest.raises(ValueError):
        native_bw150_cdi_role_workload(start, **params)


def test_supported_docker_builder_creates_single_cdi_device_request(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from gpustack_runtime.deployer.docker import DockerWorkloadPlan

    start, params = fixture(tmp_path, monkeypatch)
    plan = native_bw150_cdi_role_workload(start, **params)
    deployer = object.__new__(DockerDeployer)
    deployer._materials = {
        "HYGON_VISIBLE_DEVICES": DevicesMaterial(
            manufacturer=ManufacturerEnum.HYGON,
            cdi="hygon.com/dcu",
            runtime_values={"0": "0", "1": "1"},
        )
    }
    docker_create = Mock(return_value=SimpleNamespace(id="fake-run"))
    deployer._client = SimpleNamespace(containers=SimpleNamespace(create=docker_create))
    deployer._mutate_create_options = lambda options: options
    monkeypatch.setattr(deployer, "_reuse_or_remove_container", Mock(return_value=None))
    monkeypatch.setattr(deployer, "_get_image", Mock(return_value=params["image_id"]))
    monkeypatch.setattr(deployer, "_upload_ephemeral_files", Mock())
    from gpustack.worker.deeplink_bw150_worker import (
        OWNER_LABEL,
        native_bw150_attempt_label,
    )

    plan.labels = {
        **plan.labels,
        OWNER_LABEL: native_bw150_attempt_label(
            start.inputs.model_instance_id,
            start.inputs.revision_id,
            start.inputs.execution_id,
            start.restart_count,
        ),
    }
    dplan = DockerWorkloadPlan(**vars(plan))
    dplan.validate_and_default()
    _, run = deployer._create_containers(dplan, {}, SimpleNamespace(id="fake-pause"))
    assert len(run) == 1
    options = docker_create.call_args.kwargs
    assert options["privileged"] is False and options["cap_drop"] == ["ALL"]
    assert not options.get("devices")
    assert options["device_requests"] == [
        {
            "Driver": "cdi",
            "Count": 0,
            "DeviceIDs": ["hygon.com/dcu=" + start.inputs.role_binding.device.gpu_uuid],
            "Capabilities": [],
            "Options": {},
        }
    ]
    model = next(mount for mount in options["mounts"] if mount["Target"] == MODEL_MOUNT)
    assert model["Type"] == "bind" and model["ReadOnly"]


def test_attempt_label_keeps_whole_seal_identity_and_runtime_grammar():
    from gpustack_runtime.deployer.__types__ import validate_label_value
    from gpustack.worker.deeplink_bw150_worker import native_bw150_attempt_label

    ref = (2, 1, "opaque:execution/" + "x" * 200, 0)
    label = native_bw150_attempt_label(*ref)
    assert len(label) == 55 and label.startswith("v1-")
    validate_label_value(label)
    assert native_bw150_attempt_label(*ref) == label
    identities = (
        (3, 1, ref[2], 0),
        (2, 2, ref[2], 0),
        (2, 1, ref[2] + "!", 0),
        (2, 1, ref[2], 1),
    )
    labels = {native_bw150_attempt_label(*attempt) for attempt in identities}
    assert len(labels) == 4 and label not in labels
    for value in labels:
        validate_label_value(value)
