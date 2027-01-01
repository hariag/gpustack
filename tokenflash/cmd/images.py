import argparse

from tokenflash import (
    __benchmark_runner_version__,
    __higress_version__,
    __operator_version__,
)

from tokenflash_runtime.cmds import (
    CopyImagesSubCommand,
    ListImagesSubCommand,
    SaveImagesSubCommand,
    LoadImagesSubCommand,
    PlatformedImage,
    append_images,
)

from tokenflash.config.config import get_image_name
from tokenflash.extension import iter_plugin_classes, Plugin
from tokenflash.utils.envs import get_tokenflash_env

higress_version = __higress_version__

# Keep in sync with ALLOY_VERSION / TEMPO_VERSION in pack/Dockerfile and
# charts/tokenflash-chart/templates/{alloy,tempo}.yaml.
alloy_version = "v1.22.0"
tempo_version = "2.10.10"

ssh_server_version = "v1.4.0"
kueue_version = "v0.18.11"
node_feature_discovery_version = "v0.19.0-tokenflash1"
csi_nfs_driver_version = "v4.13.4"
csi_s3_driver_version = "v0.43.7"
csi_provisioner_version = "v6.3.0"
csi_resizer_version = "v2.2.0"
csi_snapshotter_version = "v8.6.0"
csi_livenessprobe_version = "v2.19.0"
csi_node_driver_registrar_version = "v2.17.0"
topograph_version = "v1.0.0"
mooncake_version = "0.3.14-cpu"
model_transfer_version = "v0.1.2"
modelexpress_server_version = "v0.9.0"
llm_router_version = "v0.6.4"
envoy_version = "distroless-v1.33.2"
llm_d_router_disagg_sidecar_version = "v1.1.0"
python_version = "3.12-alpine"

# Append images used by TokenFlash here. The TokenFlash image itself is appended
# from _append_self_image() instead, since it cannot be resolved at import time.
append_images(
    f"tokenflash/benchmark-runner:{__benchmark_runner_version__}",
    f"tokenflash/mirrored-higress-higress:{higress_version}",
    f"tokenflash/mirrored-higress-pilot:{higress_version}",
    f"tokenflash/mirrored-higress-gateway:{higress_version}",
    f"tokenflash/mirrored-alloy:{alloy_version}",
    f"tokenflash/mirrored-tempo:{tempo_version}",
    # TokenFlash Operator and its workload dependencies.
    # Includes SSH instances, Kueue, node discovery, and CSI storage.
    # Optional workloads use Topograph, Mooncake, model delivery, routers,
    # and the Python downloader.
    f"tokenflash/tokenflash-operator:{__operator_version__}",
    f"tokenflash/ssh-server:{ssh_server_version}",
    f"tokenflash/mirrored-kueue:{kueue_version}",
    f"tokenflash/mirrored-node-feature-discovery:{node_feature_discovery_version}",
    f"tokenflash/mirrored-csi-nfs-driver:{csi_nfs_driver_version}",
    f"tokenflash/mirrored-csi-s3-driver:{csi_s3_driver_version}",
    f"tokenflash/mirrored-csi-provisioner:{csi_provisioner_version}",
    f"tokenflash/mirrored-csi-resizer:{csi_resizer_version}",
    f"tokenflash/mirrored-csi-snapshotter:{csi_snapshotter_version}",
    f"tokenflash/mirrored-csi-livenessprobe:{csi_livenessprobe_version}",
    f"tokenflash/mirrored-csi-node-driver-registrar:{csi_node_driver_registrar_version}",
    f"tokenflash/mirrored-nvidia-topograph:{topograph_version}",
    f"tokenflash/mirrored-mooncake:{mooncake_version}",
    f"tokenflash/model-transfer:{model_transfer_version}-cuda12.9",
    f"tokenflash/model-transfer:{model_transfer_version}-rocm7.2",
    f"tokenflash/model-transfer:{model_transfer_version}-cann9.3-a5",
    f"tokenflash/mirrored-modelexpress-server:{modelexpress_server_version}",
    f"tokenflash/llm-router:{llm_router_version}",
    f"tokenflash/mirrored-envoy:{envoy_version}",
    f"tokenflash/mirrored-llm-d-router-disagg-sidecar:{llm_d_router_disagg_sidecar_version}",
    f"tokenflash/mirrored-python:{python_version}",
)


def _append_self_image():
    # Resolved through get_image_name(), the helper that also names the image
    # workers pull: repository from TOKENFLASH_IMAGE_REPO -- where the
    # --image-repo default comes from, and the only seam this command has,
    # running as its own process with no server config to read -- and version
    # from resolve_version_info(). Deferred until the images subcommand is
    # wired because plugins are loaded by then: a repackaged distribution
    # reports its own version and ships its own repository, and the baked-in
    # __version__ names an image that was never published for it.
    #
    # An image name override stays out: it is a full reference that may carry
    # its own registry, while save-images / copy-images prefix every listed
    # name with --source, which would build docker.io/quay.io/tokenflash/...
    append_images(
        get_image_name(
            image_name_override=None,
            image_repo=get_tokenflash_env("IMAGE_REPO") or "tokenflash/tokenflash",
        )
    )


def _append_plugin_images():
    # Deferred until the images subcommand is wired so a misbehaving plugin
    # can't crash unrelated CLI entry points (start, --help, version).
    for name, plugin_cls in iter_plugin_classes():
        if not (isinstance(plugin_cls, type) and issubclass(plugin_cls, Plugin)):
            continue
        try:
            append_images(*plugin_cls.extra_image_list())
        except Exception as e:
            raise RuntimeError(
                f"Failed to append images from plugin '{name}': {e}"
            ) from e


def _add_platformed_image(
    platforms_by_image: dict[str, list[str]], image: str, *platforms: str
) -> None:
    name = image.removeprefix("docker.io/")
    entry = platforms_by_image.setdefault(name, [])
    for platform in platforms:
        if platform not in entry:
            entry.append(platform)


def _pd_router_images() -> list[PlatformedImage]:
    """Collect PD CPU router images without requiring database initialization."""
    from tokenflash.schemas.role_images import embedded_role_images
    from tokenflash.utils.motor_kv_conductor import MOTOR_IMAGE, MOTOR_IMAGE_PLATFORM
    from tokenflash.utils.pd_router_launch import (
        LEGACY_NATIVE_VLLM_ROUTER_IMAGE,
        NATIVE_VLLM_ROUTER_AMD64_IMAGE,
    )

    platforms_by_image: dict[str, list[str]] = {}
    catalog = embedded_role_images()
    if catalog is not None:
        active = [img for img in catalog.images if not img.deprecated]
        for role_image in active:
            _add_platformed_image(
                platforms_by_image, role_image.image, role_image.platform
            )
        motor_programs = {"MindIE-Motor", "KV Conductor"}
        if not any(
            program.name in motor_programs for img in active for program in img.programs
        ):
            _add_platformed_image(platforms_by_image, MOTOR_IMAGE, MOTOR_IMAGE_PLATFORM)
    else:
        _add_platformed_image(
            platforms_by_image, NATIVE_VLLM_ROUTER_AMD64_IMAGE, "linux/amd64"
        )
        _add_platformed_image(
            platforms_by_image,
            LEGACY_NATIVE_VLLM_ROUTER_IMAGE,
            "linux/amd64",
            "linux/arm64",
        )
        _add_platformed_image(platforms_by_image, MOTOR_IMAGE, MOTOR_IMAGE_PLATFORM)

    return [
        PlatformedImage(name=name, platforms=platforms)
        for name, platforms in platforms_by_image.items()
    ]


def _append_pd_router_images():
    append_images(*_pd_router_images())


def setup_images_cmd(subparsers: argparse._SubParsersAction):
    _append_self_image()
    _append_pd_router_images()
    _append_plugin_images()
    ListImagesSubCommand.register(subparsers)
    SaveImagesSubCommand.register(subparsers)
    CopyImagesSubCommand.register(subparsers)
    LoadImagesSubCommand.register(subparsers)
