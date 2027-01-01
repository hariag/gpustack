from types import SimpleNamespace as Obj
from unittest.mock import Mock

import pytest

from tokenflash_runtime.deployer.docker import DockerDeployer


def _card(index, uuid=None):
    return Obj(index=index, uuid=uuid, type="cuda")


def test_nim_docker_replaces_mirrored_all_gpu_request_after_runtime_setup(monkeypatch):
    from tokenflash.worker.nim_docker import nim_docker_deployer

    monkeypatch.setattr(DockerDeployer, "is_supported", staticmethod(lambda: True))

    def mirror(self):
        def mutate(options):
            options["device_requests"] = [{"Driver": "nvidia", "Count": -1}]
            options["devices"] = ["/dev/nvidia0:/dev/nvidia0:rwm"]
            options["environment"]["NVIDIA_VISIBLE_DEVICES"] = "0,1,2,3,4,5,6,7"
            options["environment"]["CUDA_VISIBLE_DEVICES"] = "4"
            return options

        self._mutate_create_options = mutate

    monkeypatch.setattr(DockerDeployer, "_prepare_mirrored_deployment", mirror)
    deployer = nim_docker_deployer([4], [_card(4)])
    deployer._prepare_mirrored_deployment()
    options = deployer._mutate_create_options(
        dict(privileged=True, environment={"NIM_SERVER_PORT": "19999"}, mounts=["x"])
    )
    assert options["privileged"] is False
    assert not options["devices"]
    assert options["mounts"] == ["x"]
    assert options["environment"] == {
        "NIM_SERVER_PORT": "19999",
        "NVIDIA_VISIBLE_DEVICES": "4",
        "CUDA_VISIBLE_DEVICES": "0",
    }
    (request,) = options["device_requests"]
    assert request["Count"] == 0 and request["DeviceIDs"] == ["4"]
    assert request["Driver"] == "nvidia" and request["Capabilities"] == [["gpu"]]
    assert DockerDeployer._mutate_create_options is None


def test_nim_docker_prefers_assigned_uuids_and_renumbers_cuda(monkeypatch):
    from tokenflash.worker.nim_docker import nim_docker_deployer

    monkeypatch.setattr(DockerDeployer, "is_supported", staticmethod(lambda: True))
    monkeypatch.setattr(DockerDeployer, "_find_self_container", Mock(return_value=None))
    ids = [f"GPU-12345678-1234-1234-1234-1234567890{i:02d}" for i in (2, 7)]
    deployer = nim_docker_deployer([7, 2], [_card(2, ids[0]), _card(7, ids[1])])
    deployer._prepare_mirrored_deployment()
    options = deployer._mutate_create_options({"environment": {}})
    assert options["device_requests"][0]["DeviceIDs"] == ids
    assert options["environment"]["CUDA_VISIBLE_DEVICES"] == "0,1"
    assert options["environment"]["NVIDIA_VISIBLE_DEVICES"] == ",".join(ids)


@pytest.mark.parametrize(
    "assigned,detected",
    [
        ([], []),
        ([1], [_card(2)]),
        ([1, 2], [_card(1)]),
        ([1, 1], [_card(1), _card(1)]),
        ([1], [Obj(type="rocm", index=1)]),
    ],
)
def test_nim_docker_never_falls_back_to_all_gpus(monkeypatch, assigned, detected):
    from tokenflash.worker.nim_docker import nim_docker_deployer

    monkeypatch.setattr(DockerDeployer, "is_supported", staticmethod(lambda: True))
    with pytest.raises(ValueError, match="CUDA"):
        nim_docker_deployer(assigned, detected)


def test_nim_non_docker_keeps_normal_deployment(monkeypatch):
    from tokenflash.worker.nim_docker import nim_docker_deployer

    monkeypatch.setattr(DockerDeployer, "is_supported", staticmethod(lambda: False))
    assert nim_docker_deployer([], []) is None
