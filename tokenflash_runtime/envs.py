from __future__ import annotations as __future_annotations__

import contextlib
import os
from functools import lru_cache
from os import getenv as sys_getenv
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

    # Global

    TOKENFLASH_RUNTIME_LOG_LEVEL: str | None = None
    """
    Log level for the tokenflash-runtime.
    """
    TOKENFLASH_RUNTIME_LOG_TO_FILE: Path | None = None
    """
    Path of file to log to, instead of stderr.
    """
    TOKENFLASH_RUNTIME_LOG_WARNING: bool = False
    """
    Enable logging warnings when TOKENFLASH_RUNTIME_LOG_LEVEL=DEBUG.
    """
    TOKENFLASH_RUNTIME_LOG_EXCEPTION: bool = True
    """
    Enable logging exceptions when TOKENFLASH_RUNTIME_LOG_LEVEL=DEBUG.
    """

    # Detector
    TOKENFLASH_RUNTIME_DETECT: str | None = None
    """
    Detector to use (options: Auto, AMD, ASCEND, CAMBRICON, DENGLIN, HYGON, ILUVATAR, INTEL, METAX, MTHREADS, NVIDIA).
    """
    TOKENFLASH_RUNTIME_DETECT_DENGLIN_METRICS: bool = False
    """
    Query optional temperature and power metrics for Denglin GPUs through DLML.
    """
    TOKENFLASH_RUNTIME_DETECT_NO_PCI_CHECK: bool = False
    """
    Set true to disable PCI check during detection.
    Useful for WSL environments, where PCI information may not be available.
    """
    TOKENFLASH_RUNTIME_DETECT_PCI_CLASS_PREFIXES: set[str] | None = None
    """
    The PCI class prefixes to check during detection.
    When `TOKENFLASH_RUNTIME_DETECT_NO_PCI_CHECK` is false, the detector will check if the PCI class of the device starts with any of the given prefixes.
    """
    TOKENFLASH_RUNTIME_DETECT_NO_HEALTH_CHECK: bool = True
    """
    Set true to disable the health check during detection,
    which is used to determine the health status of the device.

    When enabled (set false), the check reads the device's health the way its
    vendor exposes it: a DCMI health register on Ascend, with the ECC counters
    as its fallback; a card health state on Cambricon; an uncorrected ECC error
    counter on AMD, Iluvatar and Thead; the memory health state of Level Zero
    Sysman on Intel; and on NVIDIA the ECC counter plus the
    driver's recovery state (GPU reset required, e.g. after a GSP failure). A
    query the driver errors on yields no verdict, so only a readable value
    marks the device unhealthy. Each query is a driver call per device, and
    against a wedged device it can block until the driver's RPC timeout (up to
    45s with GSP firmware).
    """
    TOKENFLASH_RUNTIME_DETECT_INFO_CACHE_TTL: int = 15
    """
    Time to live of the cached device identity, in seconds.

    A device's identity rarely changes, while its usage and health change on
    every collection, so the identity is detected once and reused until it
    expires. The default mirrors the operator's device manager monitor period.
    Set 0 to disable the cache and detect the identity on every collection.

    The value is read once per process, so it must be set before the first
    detection. A value that is not a number disables the cache.
    """
    TOKENFLASH_RUNTIME_DETECT_BACKEND_MAP_RESOURCE_KEY: dict[str, str] | None = None
    """
    The detected backend mapping to resource keys,
    e.g `{"cuda": "nvidia.com/devices", "rocm": "amd.com/devices"}`.
    Used to map the tokenflash-runner's backend name to the corresponding resource key.
    """
    TOKENFLASH_RUNTIME_DETECT_PHYSICAL_INDEX_PRIORITY: bool = False
    """
    Use physical index priority at detecting devices.
    When enabled, detectors that expose a distinct driver-physical index
    (e.g. `physical_id` on Ascend, `minor_number` on NVIDIA and Iluvatar)
    report that physical index as `Device.index` instead of the logical or
    enumeration index.
    """
    # Deployer
    TOKENFLASH_RUNTIME_DEPLOY: str | None = None
    """
    Deployer to use (options: Auto, Docker, Kubernetes, Podman).
    """
    TOKENFLASH_RUNTIME_DEPLOY_API_CALL_ERROR_DETAIL: bool = True
    """
    Enable detailing the API call error during deployment.
    """
    TOKENFLASH_RUNTIME_DEPLOY_PRINT_CONVERSION: bool = False
    """
    Enable printing the conversion during deployment.
    TokenFlash Runtime provides a unified Workload definition API,
    which will be converted to the specific Container Runtime API calls(e.g., Docker SDK, Kubernetes API, Podman SDK).
    Enabling this option will print the final converted API calls in INFO log for debugging purposes.
    """
    TOKENFLASH_RUNTIME_DEPLOY_ASYNC: bool = True
    """
    Enable asynchronous deployment.
    """
    TOKENFLASH_RUNTIME_DEPLOY_ASYNC_THREADS: int | None = None
    """
    The number of threads in the threadpool,
    which is used for asynchronous deployment operations.
    If not set, it should be min(32, system cpu cores + 4)
    """
    TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT: bool = False
    """
    Enable mirrored deployment mode.
    During deployment mirroring, when deployer deploys a workload,
    it will configure the workload with the same following settings as the deployer:
        - Container Runtime(e.g., nvidia, amd, .etc),
        - Customized environment variables,
        - Customized volume mounts,
        - Customized device or device requests,
        - Customized capabilities.
    To be noted, without `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME` configured,
    if the deployer failed to retrieve its own settings, it will skip mirrored deployment.
    """
    TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME: str | None = None
    """
    The name of the deployer.
    Works with `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT`.
    In some senses, the deployer needs to know its own name to execute mirrored deployment,
    e.g., when the deployer is a Kubernetes Pod, it need to know its own Pod name.
    """
    TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT_IGNORE_ENVIRONMENTS: (
        set[str] | None
    ) = None
    """
    The environment variable names to ignore during mirrored deployment.
    Works only when `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT` is enabled.
    """
    TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT_IGNORE_VOLUMES: set[str] | None = None
    """
    The volume mount destinations to ignore during mirrored deployment.
    Works only when `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT` is enabled.
    """
    TOKENFLASH_RUNTIME_DEPLOY_HOST_ROOT: str = "/host"
    """
    Path where the host root filesystem is mounted read-only inside the deployer container.
    Used to inspect host files (such as Ascend A5 `/etc/hccl_rootinfo.json` and `/lib/route.conf`).
    If empty, host-root file inspection is disabled.
    """
    TOKENFLASH_RUNTIME_DEPLOY_CORRECT_RUNNER_IMAGE: bool = True
    """
    Correct the tokenflash-runner image by rendering it with the host's detection.
    """
    TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY: str | None = None
    """
    Default container registry for deployer to pull images from.
    If not set, it should be "docker.io".
    If the image name already contains a registry, this setting will be ignored.
    """
    TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_USERNAME: str | None = None
    """
    Username for the default container registry.
    """
    TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_PASSWORD: str | None = None
    """
    Password for the default container registry.
    """
    TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_NAMESPACE: str | None = None
    """
    Namespace for default runtime container images.
    If not set, it should be "tokenflash".
    """
    TOKENFLASH_RUNTIME_DEPLOY_IMAGE_PULL_POLICY: str | None = None
    """
    Image pull policy for the deployer (e.g., Always, IfNotPresent, Never).
    """
    TOKENFLASH_RUNTIME_DEPLOY_LABEL_PREFIX: str | None = None
    """
    Label prefix for the deployer.
    """
    TOKENFLASH_RUNTIME_DEPLOY_CDI_SPECS_DIRECTORY: Path | None = None
    """
    During deployment, path of directory containing Container Device Interface (CDI) specifications,
    or the directory to generate CDI specifications into.
    If not set, it should be "/var/run/cdi".
    """
    TOKENFLASH_RUNTIME_DEPLOY_AUTOMAP_RESOURCE_KEY: str | None = None
    """
    The resource key to use for automatic mapping of container backend visible devices environment variables,
    which is used to tell deployer do a device detection and get the corresponding resource key before mapping.
    e.g., "tokenflash.ai/devices".
    """
    TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_CDI: dict[str, str] | None = None
    """
    Manual mapping of container device interfaces,
    which is used to tell the Container Runtime which devices to inject into the container,
    e.g., `{"nvidia.com/devices": "nvidia.com/gpu", "amd.com/devices": "amd.com/gpu"}`.
    The key is the resource key, and the value is the Container Device Interface(CDI) key.
    """
    TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_VISIBLE_DEVICES: (
        dict[str, str] | None
    ) = None
    """
    Manual mapping of runtime visible devices environment variables,
    which is used to tell the Container Runtime which devices to inject into the container,
    e.g., `{"nvidia.com/devices": "NVIDIA_VISIBLE_DEVICES", "amd.com/devices": "AMD_VISIBLE_DEVICES"}`.
    The key is the resource key, and the value is the environment variable name.
    """
    TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_BACKEND_VISIBLE_DEVICES: (
        dict[str, list[str]] | None
    ) = None
    """
    Manual mapping of backend visible devices environment variables,
    which is used to tell the Device Runtime (e.g., ROCm, CUDA, OneAPI) which devices to use inside the container,
    e.g., `{"nvidia.com/devices": ["CUDA_VISIBLE_DEVICES"], "amd.com/devices": ["ROCR_VISIBLE_DEVICES"]}`.
    The key is the resource key, and the value is a list of environment variable names.
    """
    TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_CLASS: dict[str, str] | None = (
        None
    )
    """
    Manual mapping of Kubernetes RuntimeClass names,
    which is used to tell the Kubernetes Deployer which RuntimeClass to run the workload Pod with,
    e.g., `{"nvidia.com/gpu": "nvidia", "huawei.com/npu": "ascend"}`.
    The key is the device plugin base resource key, and the value is the RuntimeClass name.
    During deployment, if any container requests a resource of a mapped family
    (the base key or one of its suffixed variants, e.g., "huawei.com/npu.sliced"),
    and a RuntimeClass object with the mapped name exists in the cluster,
    the workload Pod carries that RuntimeClass name.
    """
    TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_DOCKER_RUNTIME: dict[str, str] | None = (
        None
    )
    """
    Manual mapping of Docker OCI runtime names by accelerator resource key,
    e.g., `{"denglinai.com/devices": "dlrt"}`.
    The runtime is selected only for containers requesting the mapped resource.
    """
    TOKENFLASH_RUNTIME_DEPLOY_RUNTIME_VISIBLE_DEVICES_VALUE_UUID: set[str] | None = None
    """
    Apply UUIDs for the given runtime visible devices environment variables.
    """
    TOKENFLASH_RUNTIME_DEPLOY_BACKEND_VISIBLE_DEVICES_VALUE_ALIGNMENT: (
        set[str] | None
    ) = None
    """
    Enable value alignment for the given backend visible devices environment variables.
    When detected devices are considered to be partially mapped (starting from a non-zero value or not contiguous),
    alignment is performed to ensure they are correctly identified.
    """
    TOKENFLASH_RUNTIME_DEPLOY_CPU_AFFINITY: bool = False
    """
    Enable CPU affinity for deployed workloads.
    """
    TOKENFLASH_RUNTIME_DEPLOY_NUMA_AFFINITY: bool = False
    """
    Enable NUMA affinity for deployed workloads.
    When enabled, `TOKENFLASH_RUNTIME_DEPLOY_CPU_AFFINITY` is also implied.
    """

    # Deployer

    # Docker
    TOKENFLASH_RUNTIME_DOCKER_HOST: str | None = None
    """
    Host for Docker connection.
    Used to override the default Docker host.
    Default is `http+unix:///var/run/docker.sock`.
    """
    TOKENFLASH_RUNTIME_DOCKER_MIRRORED_NAME_FILTER_LABELS: dict[str, str] | None = None
    """
    Filter labels for selecting the mirrored deployer container in Docker.
    Only works when `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME` is not set.
    Normally, it should be injected automatically via CI without any manual configuration.
    """
    TOKENFLASH_RUNTIME_DOCKER_IMAGE_NO_PULL_VISUALIZATION: bool = False
    """
    Disable image pull visualization in Docker deployer.
    """
    TOKENFLASH_RUNTIME_DOCKER_PAUSE_IMAGE: str | None = None
    """
    Container image used for the pause container in Docker.
    """
    TOKENFLASH_RUNTIME_DOCKER_UNHEALTHY_RESTART_IMAGE: str | None = None
    """
    Container image used for unhealthy restart container in Docker.
    """
    TOKENFLASH_RUNTIME_DOCKER_MUTE_ORIGINAL_HEALTHCHECK: bool = True
    """
    Mute the original healthcheck of the container in Docker.
    """
    TOKENFLASH_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY: str | None = None
    """
    Resource injection policy for the Docker deployer (e.g., Env, CDI).
    `Env`: Injects resources using standard environment variable, based on `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_VISIBLE_DEVICES`.
    `CDI`: Injects resources using CDI, based on `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_CDI`.
    """
    TOKENFLASH_RUNTIME_DOCKER_CDI_SPECS_GENERATE: bool = True
    """
    Generate CDI specifications during deployment when using CDI resource injection policy,
    requires `TOKENFLASH_RUNTIME_DEPLOY_CDI_SPECS_DIRECTORY` to exist.
    Works only when `TOKENFLASH_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY` is set to `CDI`.
    Using internal knowledge to generate the CDI specifications for deployer,
    if the output file conflicts with other tools generating CDI specifications(e.g., NVIDIA Container Toolkit),
    please disable this and remove the output file manually.
    """
    # Kubernetes
    TOKENFLASH_RUNTIME_KUBERNETES_NODE_NAME: str | None = None
    """
    Name of the Kubernetes Node to deploy workloads to,
    if not set, take the first Node name from the cluster.
    """
    TOKENFLASH_RUNTIME_KUBERNETES_NAMESPACE: str | None = None
    """
    Namespace of the Kubernetes to deploy workloads to.
    """
    TOKENFLASH_RUNTIME_KUBERNETES_DOMAIN_SUFFIX: str | None = None
    """
    Domain suffix for Kubernetes services.
    """
    TOKENFLASH_RUNTIME_KUBERNETES_SERVICE_TYPE: str | None = None
    """
    Service type for Kubernetes services (e.g., ClusterIP, NodePort, LoadBalancer).
    """
    TOKENFLASH_RUNTIME_KUBERNETES_QUORUM_READ: bool = False
    """
    Whether to use quorum read for Kubernetes services.
    """
    TOKENFLASH_RUNTIME_KUBERNETES_DELETE_PROPAGATION_POLICY: str | None = None
    """
    Deletion propagation policy for Kubernetes resources (e.g., Foreground, Background, Orphan).
    """
    TOKENFLASH_RUNTIME_KUBERNETES_RESOURCE_INJECTION_POLICY: str | None = None
    """
    Resource injection policy for the Kubernetes deployer (e.g., Auto, Env, KDP).
    `Auto`: Automatically choose the resource injection policy based on the environment.
    `Env`: Injects resources using standard environment variable, depends on underlying Container Toolkit, based on `TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_VISIBLE_DEVICES`.
    `KDP`: Injects resources using Kubernetes Device Plugin.
    """
    TOKENFLASH_RUNTIME_KUBERNETES_KDP_NO_KUEUE_ADMISSION: bool = False
    """
    Resource injection using Kubernetes Device Plugin without queue admission.
    """
    # Podman
    TOKENFLASH_RUNTIME_PODMAN_HOST: str | None = None
    """
    Host for Podman connection.
    Used to override the default Podman host.
    Default is `http+unix:///run/podman/podman.sock`.
    """
    TOKENFLASH_RUNTIME_PODMAN_MIRRORED_NAME_FILTER_LABELS: dict[str, str] | None = None
    """
    Filter labels for selecting the mirrored deployer container in Podman.
    Only works when `TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME` is not set.
    Normally, it should be injected automatically via CI without any manual configuration.
    Default is same as `TOKENFLASH_RUNTIME_DOCKER_MIRRORED_NAME_FILTER_LABELS`.
    """
    TOKENFLASH_RUNTIME_PODMAN_IMAGE_NO_PULL_VISUALIZATION: bool = False
    """
    Disable image pull visualization in Podman deployer.
    Default is same as `TOKENFLASH_RUNTIME_DOCKER_IMAGE_NO_PULL_VISUALIZATION`.
    """
    TOKENFLASH_RUNTIME_PODMAN_PAUSE_IMAGE: str | None = None
    """
    Container image used for the pause container in Podman.
    Default is same as `TOKENFLASH_RUNTIME_DOCKER_PAUSE_IMAGE`.
    """
    TOKENFLASH_RUNTIME_PODMAN_UNHEALTHY_RESTART_IMAGE: str | None = None
    """
    Container image used for unhealthy restart container in Podman.
    Default is same as `TOKENFLASH_RUNTIME_DOCKER_UNHEALTHY_RESTART_IMAGE`.
    """
    TOKENFLASH_RUNTIME_PODMAN_MUTE_ORIGINAL_HEALTHCHECK: bool = True
    """
    Mute the original healthcheck of the container in Podman.
    Default is same as `TOKENFLASH_RUNTIME_DOCKER_MUTE_ORIGINAL_HEALTHCHECK`.
    """
    TOKENFLASH_RUNTIME_PODMAN_CDI_SPECS_GENERATE: bool = True
    """
    Generate CDI specifications during deployment,
    requires `TOKENFLASH_RUNTIME_DEPLOY_CDI_SPECS_DIRECTORY` to exist.
    Using internal knowledge to generate the CDI specifications for deployer,
    if the output file conflicts with other tools generating CDI specifications(e.g., NVIDIA Container Toolkit),
    please disable this and remove the output file manually.
    Default is same as `TOKENFLASH_RUNTIME_DOCKER_CDI_SPECS_GENERATE`.
    """

# --8<-- [start:env-vars-definition]

variables: dict[str, Callable[[], Any]] = {
    # Global
    "TOKENFLASH_RUNTIME_LOG_LEVEL": lambda: getenv(
        "TOKENFLASH_RUNTIME_LOG_LEVEL",
        "INFO",
    ),
    "TOKENFLASH_RUNTIME_LOG_TO_FILE": lambda: mkdir_path(
        getenv(
            "TOKENFLASH_RUNTIME_LOG_TO_FILE",
        ),
        parents_only=True,
    ),
    "TOKENFLASH_RUNTIME_LOG_WARNING": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_LOG_WARNING",
            "0",
        ),
    ),
    "TOKENFLASH_RUNTIME_LOG_EXCEPTION": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_LOG_EXCEPTION",
            "1",
        ),
    ),
    # Detector
    "TOKENFLASH_RUNTIME_DETECT": lambda: getenv(
        "TOKENFLASH_RUNTIME_DETECT",
        "Auto",
    ),
    "TOKENFLASH_RUNTIME_DETECT_DENGLIN_METRICS": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DETECT_DENGLIN_METRICS",
            "0",
        ),
    ),
    "TOKENFLASH_RUNTIME_DETECT_NO_PCI_CHECK": lambda: ternary(
        lambda: getenv("TOKENFLASH_RUNTIME_DETECT_NO_PCI_CHECK") is not None,
        lambda: to_bool(getenv("TOKENFLASH_RUNTIME_DETECT_NO_PCI_CHECK")),
        lambda: any(x in get_os_release() for x in ("microsoft", "wsl")),
    ),
    "TOKENFLASH_RUNTIME_DETECT_PCI_CLASS_PREFIXES": lambda: to_set(
        getenvs(
            [
                "TOKENFLASH_RUNTIME_DETECT_PCI_CLASS_PREFIXES",
                "TOKENFLASH_PCI_CLASS_PREFIXES",
            ],
            "02,03,0b,12",
        ),
        sep=",",
    ),
    "TOKENFLASH_RUNTIME_DETECT_NO_HEALTH_CHECK": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DETECT_NO_HEALTH_CHECK",
            "1",
        ),
    ),
    "TOKENFLASH_RUNTIME_DETECT_INFO_CACHE_TTL": lambda: (
        to_int(
            getenv(
                "TOKENFLASH_RUNTIME_DETECT_INFO_CACHE_TTL",
                "15",
            ),
        )
        or 0
    ),
    "TOKENFLASH_RUNTIME_DETECT_BACKEND_MAP_RESOURCE_KEY": lambda: to_dict(
        getenv(
            "TOKENFLASH_RUNTIME_DETECT_BACKEND_MAP_RESOURCE_KEY",
            "rocm=amd.com/devices;"
            "cann=huawei.com/devices;"
            "neuware=cambricon.com/devices;"
            "dl=denglinai.com/devices;"
            "dtk=hygon.com/devices;"
            "corex=iluvatar.ai/devices;"
            "oneapi=intel.com/devices;"
            "maca=metax-tech.com/devices;"
            "musa=mthreads.com/devices;"
            "cuda=nvidia.com/devices;"
            "hggc=alibabacloud.com/devices;",
        ),
    ),
    "TOKENFLASH_RUNTIME_DETECT_PHYSICAL_INDEX_PRIORITY": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DETECT_PHYSICAL_INDEX_PRIORITY",
            "0",
        ),
    ),
    # Deployer
    "TOKENFLASH_RUNTIME_DEPLOY": lambda: getenv(
        "TOKENFLASH_RUNTIME_DEPLOY",
        "Auto",
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_API_CALL_ERROR_DETAIL": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_API_CALL_ERROR_DETAIL",
            "1",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_PRINT_CONVERSION": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_PRINT_CONVERSION",
            "0",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_ASYNC": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_ASYNC",
            "1",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_ASYNC_THREADS": lambda: to_int(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_ASYNC_THREADS",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT",
            "0",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME": lambda: getenv(
        "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_NAME",
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT_IGNORE_ENVIRONMENTS": lambda: to_set(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT_IGNORE_ENVIRONMENTS",
        ),
        sep=";",
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT_IGNORE_VOLUMES": lambda: to_set(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT_IGNORE_VOLUMES",
        ),
        sep=";",
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_HOST_ROOT": lambda: trim_str(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_HOST_ROOT",
            "/host",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_CORRECT_RUNNER_IMAGE": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_CORRECT_RUNNER_IMAGE",
            "1",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY": lambda: trim_str(
        getenvs(
            [
                "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY",
                # TODO(thxCode): Backward compatibility, remove in v0.1.45 later.
                "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_REGISTRY",
                # Compatible with tokenflash/tokenflash.
                "TOKENFLASH_SYSTEM_DEFAULT_CONTAINER_REGISTRY",
                # Legacy compatibility.
                "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_IMAGE_REGISTRY",
            ],
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_USERNAME": lambda: trim_str(
        getenvs(
            [
                "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_USERNAME",
                # TODO(thxCode): Backward compatibility, remove in v0.1.45 later.
                "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_REGISTRY_USERNAME",
                # Legacy compatibility.
                "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_IMAGE_REGISTRY_USERNAME",
            ],
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_PASSWORD": lambda: getenvs(
        [
            "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_REGISTRY_PASSWORD",
            # TODO(thxCode): Backward compatibility, remove in v0.1.45 later.
            "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_REGISTRY_PASSWORD",
            # Legacy compatibility.
            "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_IMAGE_REGISTRY_PASSWORD",
        ],
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_NAMESPACE": lambda: trim_str(
        getenvs(
            [
                "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_CONTAINER_NAMESPACE",
                # Legacy compatibility.
                "TOKENFLASH_RUNTIME_DEPLOY_DEFAULT_IMAGE_NAMESPACE",
            ],
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_IMAGE_PULL_POLICY": lambda: choice(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_IMAGE_PULL_POLICY",
        ),
        options=["Always", "IfNotPresent", "Never"],
        default="IfNotPresent",
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_LABEL_PREFIX": lambda: getenv(
        "TOKENFLASH_RUNTIME_DEPLOY_LABEL_PREFIX",
        "runtime.tokenflash.ai",
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_CDI_SPECS_DIRECTORY": lambda: mkdir_path(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_CDI_SPECS_DIRECTORY",
            "/var/run/cdi",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_AUTOMAP_RESOURCE_KEY": lambda: getenv(
        "TOKENFLASH_RUNTIME_DEPLOY_AUTOMAP_RESOURCE_KEY",
        "tokenflash.ai/devices",
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_CDI": lambda: to_dict(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_CDI",
            "amd.com/devices=amd.com/gpu;"
            "huawei.com/devices=huawei.com/npu;"
            "cambricon.com/devices=cambricon.com/mlu;"
            "hygon.com/devices=hygon.com/dcu;"
            "iluvatar.ai/devices=iluvatar.com/gpu;"
            "intel.com/devices=intel.com/gpu;"
            "metax-tech.com/devices=metax-tech.com/gpu;"
            "mthreads.com/devices=mthreads.com/gpu;"
            "nvidia.com/devices=nvidia.com/gpu;"
            "alibabacloud.com/devices=alibabacloud.com/ppu;",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_CLASS": lambda: to_dict(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_CLASS",
            "amd.com/gpu=amd;"
            "huawei.com/npu=ascend;"
            "cambricon.com/mlu=cambricon;"
            "iluvatar.com/gpu=iluvatar;"
            "mthreads.com/gpu=mthreads;"
            "nvidia.com/gpu=nvidia;",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_DOCKER_RUNTIME": lambda: to_dict(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_DOCKER_RUNTIME",
            "denglinai.com/devices=dlrt;",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_VISIBLE_DEVICES": lambda: to_dict(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_RUNTIME_VISIBLE_DEVICES",
            "amd.com/devices=AMD_VISIBLE_DEVICES;"
            "huawei.com/devices=ASCEND_VISIBLE_DEVICES;"
            "cambricon.com/devices=CAMBRICON_VISIBLE_DEVICES;"
            "denglinai.com/devices=DENGLIN_DEVICES;"
            "hygon.com/devices=HYGON_VISIBLE_DEVICES;"
            "iluvatar.ai/devices=IX_VISIBLE_DEVICES;"
            "intel.com/devices=INTEL_VISIBLE_DEVICES;"
            "metax-tech.com/devices=CUDA_VISIBLE_DEVICES;"
            "mthreads.com/devices=MTHREADS_VISIBLE_DEVICES;"
            "nvidia.com/devices=NVIDIA_VISIBLE_DEVICES;"
            "alibabacloud.com/devices=NVIDIA_VISIBLE_DEVICES;",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_BACKEND_VISIBLE_DEVICES": lambda: to_dict(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_RESOURCE_KEY_MAP_BACKEND_VISIBLE_DEVICES",
            "amd.com/devices=HIP_VISIBLE_DEVICES;"
            "huawei.com/devices=ASCEND_RT_VISIBLE_DEVICES,NPU_VISIBLE_DEVICES;"
            "cambricon.com/devices=MLU_VISIBLE_DEVICES;"
            "denglinai.com/devices=CUDA_VISIBLE_DEVICES;"
            "hygon.com/devices=HIP_VISIBLE_DEVICES;"
            "iluvatar.ai/devices=CUDA_VISIBLE_DEVICES;"
            "intel.com/devices=ZE_AFFINITY_MASK;"
            "metax-tech.com/devices=CUDA_VISIBLE_DEVICES;"
            "mthreads.com/devices=CUDA_VISIBLE_DEVICES,MUSA_VISIBLE_DEVICES;"
            "nvidia.com/devices=CUDA_VISIBLE_DEVICES;"
            "alibabacloud.com/devices=CUDA_VISIBLE_DEVICES;",
        ),
        list_sep=",",
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_RUNTIME_VISIBLE_DEVICES_VALUE_UUID": lambda: to_set(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_RUNTIME_VISIBLE_DEVICES_VALUE_UUID",
            "NVIDIA_VISIBLE_DEVICES,INTEL_VISIBLE_DEVICES",
        ),
        sep=",",
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_BACKEND_VISIBLE_DEVICES_VALUE_ALIGNMENT": lambda: to_set(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_BACKEND_VISIBLE_DEVICES_VALUE_ALIGNMENT",
            "ASCEND_RT_VISIBLE_DEVICES,NPU_VISIBLE_DEVICES",
        ),
        sep=",",
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_CPU_AFFINITY": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_CPU_AFFINITY",
            "0",
        ),
    ),
    "TOKENFLASH_RUNTIME_DEPLOY_NUMA_AFFINITY": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DEPLOY_NUMA_AFFINITY",
            "0",
        ),
    ),
    # Deployer
    # Docker
    "TOKENFLASH_RUNTIME_DOCKER_HOST": lambda: trim_str(
        getenvs(
            [
                "TOKENFLASH_RUNTIME_DOCKER_HOST",
                # Fallback to standard Docker environment variable.
                "DOCKER_HOST",
            ],
            "http+unix:///var/run/docker.sock",
        ),
    ),
    "TOKENFLASH_RUNTIME_DOCKER_MIRRORED_NAME_FILTER_LABELS": lambda: to_dict(
        getenv(
            "TOKENFLASH_RUNTIME_DOCKER_MIRRORED_NAME_FILTER_LABELS",
        ),
        sep=";",
    ),
    "TOKENFLASH_RUNTIME_DOCKER_IMAGE_NO_PULL_VISUALIZATION": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DOCKER_IMAGE_NO_PULL_VISUALIZATION",
            "0",
        ),
    ),
    "TOKENFLASH_RUNTIME_DOCKER_PAUSE_IMAGE": lambda: getenv(
        "TOKENFLASH_RUNTIME_DOCKER_PAUSE_IMAGE",
        "tokenflash/runtime:pause",
    ),
    "TOKENFLASH_RUNTIME_DOCKER_UNHEALTHY_RESTART_IMAGE": lambda: getenv(
        "TOKENFLASH_RUNTIME_DOCKER_UNHEALTHY_RESTART_IMAGE",
        "tokenflash/runtime:health",
    ),
    "TOKENFLASH_RUNTIME_DOCKER_MUTE_ORIGINAL_HEALTHCHECK": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_DOCKER_MUTE_ORIGINAL_HEALTHCHECK",
            "1",
        ),
    ),
    "TOKENFLASH_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY": lambda: choice(
        getenv(
            "TOKENFLASH_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY",
        ),
        options=["Env", "CDI"],
        default="Env",
    ),
    "TOKENFLASH_RUNTIME_DOCKER_CDI_SPECS_GENERATE": lambda: ternary(
        lambda: (
            getenv("TOKENFLASH_RUNTIME_DOCKER_RESOURCE_INJECTION_POLICY", "Env")
            == "Env"
        ),
        lambda: False,
        lambda: to_bool(getenv("TOKENFLASH_RUNTIME_DOCKER_CDI_SPECS_GENERATE", "1")),
    ),
    # Kubernetes
    "TOKENFLASH_RUNTIME_KUBERNETES_NODE_NAME": lambda: getenv(
        "TOKENFLASH_RUNTIME_KUBERNETES_NODE_NAME",
    ),
    "TOKENFLASH_RUNTIME_KUBERNETES_NAMESPACE": lambda: getenv(
        "TOKENFLASH_RUNTIME_KUBERNETES_NAMESPACE",
        "default",
    ),
    "TOKENFLASH_RUNTIME_KUBERNETES_DOMAIN_SUFFIX": lambda: getenv(
        "TOKENFLASH_RUNTIME_KUBERNETES_DOMAIN_SUFFIX",
        "cluster.local",
    ),
    "TOKENFLASH_RUNTIME_KUBERNETES_SERVICE_TYPE": lambda: choice(
        getenv(
            "TOKENFLASH_RUNTIME_KUBERNETES_SERVICE_TYPE",
        ),
        options=["ClusterIP", "NodePort", "LoadBalancer"],
        default="ClusterIP",
    ),
    "TOKENFLASH_RUNTIME_KUBERNETES_QUORUM_READ": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_KUBERNETES_QUORUM_READ",
            "0",
        ),
    ),
    "TOKENFLASH_RUNTIME_KUBERNETES_DELETE_PROPAGATION_POLICY": lambda: choice(
        getenv(
            "TOKENFLASH_RUNTIME_KUBERNETES_DELETE_PROPAGATION_POLICY",
        ),
        options=["Foreground", "Background", "Orphan"],
        default="Foreground",
    ),
    "TOKENFLASH_RUNTIME_KUBERNETES_RESOURCE_INJECTION_POLICY": lambda: choice(
        getenv(
            "TOKENFLASH_RUNTIME_KUBERNETES_RESOURCE_INJECTION_POLICY",
        ),
        options=["Auto", "Env", "KDP"],
        default="Auto",
    ),
    "TOKENFLASH_RUNTIME_KUBERNETES_KDP_NO_KUEUE_ADMISSION": lambda: to_bool(
        getenv(
            "TOKENFLASH_RUNTIME_KUBERNETES_KDP_NO_KUEUE_ADMISSION",
            "0",
        ),
    ),
    # Podman
    "TOKENFLASH_RUNTIME_PODMAN_HOST": lambda: trim_str(
        getenvs(
            [
                "TOKENFLASH_RUNTIME_PODMAN_HOST",
                # Fallback to standard Podman environment variable.
                "CONTAINER_HOST",
            ],
            "http+unix:///run/podman/podman.sock",
        ),
    ),
    "TOKENFLASH_RUNTIME_PODMAN_MIRRORED_NAME_FILTER_LABELS": lambda: to_dict(
        getenvs(
            [
                "TOKENFLASH_RUNTIME_PODMAN_MIRRORED_NAME_FILTER_LABELS",
                # Fallback to Docker's setting.
                "TOKENFLASH_RUNTIME_DOCKER_MIRRORED_NAME_FILTER_LABELS",
            ],
        ),
        sep=";",
    ),
    "TOKENFLASH_RUNTIME_PODMAN_IMAGE_NO_PULL_VISUALIZATION": lambda: to_bool(
        getenvs(
            [
                "TOKENFLASH_RUNTIME_PODMAN_IMAGE_NO_PULL_VISUALIZATION",
                # Fallback to Docker's setting.
                "TOKENFLASH_RUNTIME_DOCKER_IMAGE_NO_PULL_VISUALIZATION",
            ],
            "0",
        ),
    ),
    "TOKENFLASH_RUNTIME_PODMAN_PAUSE_IMAGE": lambda: getenvs(
        [
            "TOKENFLASH_RUNTIME_PODMAN_PAUSE_IMAGE",
            # Fallback to Docker's setting.
            "TOKENFLASH_RUNTIME_DOCKER_PAUSE_IMAGE",
        ],
        "tokenflash/runtime:pause",
    ),
    "TOKENFLASH_RUNTIME_PODMAN_UNHEALTHY_RESTART_IMAGE": lambda: getenvs(
        [
            "TOKENFLASH_RUNTIME_PODMAN_UNHEALTHY_RESTART_IMAGE",
            # Fallback to Docker's setting.
            "TOKENFLASH_RUNTIME_DOCKER_UNHEALTHY_RESTART_IMAGE",
        ],
        "tokenflash/runtime:health",
    ),
    "TOKENFLASH_RUNTIME_PODMAN_MUTE_ORIGINAL_HEALTHCHECK": lambda: to_bool(
        getenvs(
            [
                "TOKENFLASH_RUNTIME_PODMAN_MUTE_ORIGINAL_HEALTHCHECK",
                # Fallback to Docker's setting.
                "TOKENFLASH_RUNTIME_DOCKER_MUTE_ORIGINAL_HEALTHCHECK",
            ],
            "1",
        ),
    ),
    "TOKENFLASH_RUNTIME_PODMAN_CDI_SPECS_GENERATE": lambda: to_bool(
        getenvs(
            [
                "TOKENFLASH_RUNTIME_PODMAN_CDI_SPECS_GENERATE",
                # Fallback to Docker's setting.
                "TOKENFLASH_RUNTIME_DOCKER_CDI_SPECS_GENERATE",
            ],
            "1",
        ),
    ),
}


# --8<-- [end:env-vars-definition]


@lru_cache
def __getattr__(name: str):
    # lazy evaluation of environment variables
    if name in variables:
        return variables[name]()
    msg = f"module {__name__} has no attribute {name}"
    raise AttributeError(msg)


def __dir__():
    return list(variables.keys())


def expand_path(path: Path | str) -> Path | str:
    """
    Expand a path, resolving `~` and environment variables.

    Args:
        path (str | Path): The path to expand.

    Returns:
        str | Path: The expanded path.

    """
    if isinstance(path, str):
        return str(Path(path).expanduser().resolve())
    return path.expanduser().resolve()


def mkdir_path(path: Path | str | None, parents_only: bool = False) -> Path | None:
    """
    Create a directory if it does not exist.

    Args:
        path (str | Path): The path to the directory.
        parents_only (bool): If True, only create parent directories.

    """
    if not path:
        return None
    if isinstance(path, str):
        path = Path(path)
    if parents_only:
        path.parent.mkdir(parents=True, exist_ok=True)
    else:
        path.mkdir(parents=True, exist_ok=True)
    return path


def trim_str(value: str | None) -> str | None:
    """
    Trim leading and trailing whitespace from a string.

    Args:
        value:
            The string to trim.

    Returns:
        The trimmed string, or None if the input is None.

    """
    if value is not None:
        return value.strip()
    return None


def to_bool(value: str | None) -> bool:
    """
    Convert a string to a boolean.

    Args:
        value:
            The value to check.

    Returns:
        bool: True if the value is considered true, False otherwise.

    """
    if value:
        return value.lower() in ("1", "true", "yes", "on")
    return False


def to_int(value: str | None) -> int | None:
    """
    Convert a string to an integer.

    Args:
        value:
            The string to convert.

    Returns:
        The converted integer, or None if the input is None.

    """
    if value:
        try:
            return int(value)
        except (ValueError, TypeError):
            pass
    return None


def to_float(value: str | None) -> float | None:
    """
    Convert a string to a float.

    Args:
        value:
            The string to convert.

    Returns:
        The converted float, or None if the input is None.

    """
    if value:
        try:
            return float(value)
        except (ValueError, TypeError):
            pass
    return None


def to_dict(
    value: str,
    sep: str = ";",
    list_sep: str | None = None,
) -> dict[str, str] | dict[str, list[str]]:
    """
    Convert a (sep)-separated string to a dictionary.
    If list_sep is provided, values containing list_sep will be split into lists.

    Args:
        value:
            The (sep)-separated string.
        sep:
            The separator used in the string.
        list_sep:
            Separator for splitting values into lists.

    Returns:
        The resulting dictionary.

    """
    if not value:
        return {}

    result = {}
    for item in value.split(sep):
        if "=" in item:
            key, val = item.split("=", 1)
            key = key.strip()
            val = val.strip()
            if list_sep:
                val = to_list(val, sep=list_sep)
        else:
            key = item.strip()
            val = ""
            if list_sep:
                val = []

        if key:
            result[key] = val
    return result


def to_list(value: str | None, sep: str = ",") -> list[str]:
    """
    Convert a (sep)-separated string to a list.

    Args:
        value:
            The (sep)-separated string.
        sep:
            The separator used in the string.

    Returns:
        The resulting list.

    """
    if not value:
        return []
    return [item.strip() for item in value.split(sep) if item.strip()]


def to_set(value: str | None, sep: str = ",") -> set[str]:
    """
    Convert a (sep)-separated string to a set.

    Args:
        value:
            The (sep)-separated string.
        sep:
            The separator used in the string.

    Returns:
        The resulting set.

    """
    if not value:
        return set()
    return {item.strip() for item in value.split(sep) if item.strip()}


def choice(value: str | None, options: list[str], default: str = "") -> str:
    """
    Check if a value is one of the given options.

    Args:
        value (str): The value to check.
        options (list[str]): The list of options.
        default (str): The default value if the value is not in the options.

    Returns:
        The value if it is in the options, otherwise the default value.

    """
    if value is None:
        return default
    if value in options:
        return value
    return default


def ternary(
    condition: callable,
    true_callback: callable,
    false_callback: callable,
) -> Any:
    """
    A ternary function that evaluates a condition and returns the result of one of two callbacks.

    Args:
        condition (callable): A callable that returns a boolean value.
        true_callback (callable): A callable to be executed if the condition is True.
        false_callback (callable): A callable to be executed if the condition is False.

    Returns:
        The result of true_callback if condition is True, otherwise the result of false_callback.

    """
    if condition():
        return true_callback()
    return false_callback()


_ENV_PREFIX = "TOKENFLASH_RUNTIME_"


def getenv(key: str, default=None) -> any | None:
    """
    Get the value of an environment variable.
    Try headless module variable if the key starts with "TOKENFLASH_RUNTIME_".

    Args:
        key:
            The environment variable key.
        default:
            The default value if the key is not found.

    Returns:
        The value of the environment variable if it exists, otherwise None.

    """
    value = sys_getenv(key)
    if value is not None:
        return value
    if key.startswith(_ENV_PREFIX):
        headless_key = key.removeprefix(_ENV_PREFIX)
        return sys_getenv(headless_key, default)
    return default


def getenvs(keys: list[str], default=None) -> any | None:
    """
    Get the value of an environment variable.
    Return the first found value among the provided keys.

    Args:
        keys:
            The environment variable key(s).
        default:
            The default value if none of the keys are found.

    Returns:
        The value of the environment variable if it exists, otherwise None.

    """
    for key in keys:
        value = getenv(key)
        if value is not None:
            return value
    return default


def get_os_release() -> str:
    """
    Get the operating system release information.

    Returns:
        The OS release string if available, otherwise "unknown".

    """
    release = "unknown"
    with contextlib.suppress(Exception):
        r = os.uname()
        if hasattr(r, "release"):
            release = r.release.lower()
    return release
