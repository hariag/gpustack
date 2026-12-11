"""Dynamo vLLM P/D on the standard host-network workload path."""

import hashlib
import os
import re
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import requests

from gpustack.schemas.models import RoleNameEnum
from gpustack.utils.command import find_last_parameter
from gpustack.utils.dynamo import (
    DYNAMO_ENDPOINTS_ENV,
    DYNAMO_GPU_MEMORY_UTILIZATION,
    DYNAMO_LMCACHE_MODE,
    DYNAMO_PREFIX_ENV,
)
from gpustack.worker.backends.custom import CustomServer


def discovery_settings() -> Tuple[str, str]:
    """Return platform-managed coordinates; never take them from a deployment."""
    endpoints = os.environ.get(DYNAMO_ENDPOINTS_ENV, "")
    prefix = os.environ.get(DYNAMO_PREFIX_ENV, "")
    try:
        urls = [urlsplit(value.strip()) for value in endpoints.split(",")]
        valid = all(
            url.scheme in ("http", "https")
            and url.hostname
            and url.port
            and url.username is None
            and url.password is None
            and url.path in ("", "/")
            and not url.query
            and not url.fragment
            for url in urls
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(
            f"Configure {DYNAMO_ENDPOINTS_ENV} on each Dynamo Worker "
            "with private etcd HTTP(S) endpoints including explicit ports."
        )
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,23}", prefix):
        raise ValueError(
            f"Configure {DYNAMO_PREFIX_ENV} on each Dynamo Worker "
            "with an installation-specific lowercase prefix (1–24 characters)."
        )
    return ",".join(value.strip() for value in endpoints.split(",")), prefix


def discovery_namespace(prefix: str, model_id: int, group_id: str) -> str:
    if not group_id:
        raise ValueError("Dynamo requires a P/D placement group.")
    group = hashlib.sha256(group_id.encode()).hexdigest()[:16]
    return f"{prefix}-{model_id}-{group}"


def frontend_has_model(worker_ip: str, port: int, name: str, timeout: int) -> bool:
    """A listening HTTP process is not a serving deployment."""
    try:
        host = f"[{worker_ip}]" if ":" in worker_ip else worker_ip
        response = requests.get(
            f"http://{host}:{port}/v1/models", timeout=timeout, allow_redirects=False
        )
        if response.status_code != 200:
            return False
        data = response.json()
        models = data.get("data") if isinstance(data, dict) else None
        return isinstance(models, list) and any(
            isinstance(item, dict) and item.get("id") == name for item in models
        )
    except (requests.RequestException, ValueError):
        return False


class DynamoServer(CustomServer):
    def _get_configured_env(self, is_distributed: bool = False) -> Dict[str, str]:
        env = super()._get_configured_env(is_distributed=is_distributed)
        endpoints, _ = discovery_settings()
        # Keep the Worker settings out of the container except for the exact
        # values needed by the Dynamo control plane.
        env.pop(DYNAMO_ENDPOINTS_ENV, None)
        env.pop(DYNAMO_PREFIX_ENV, None)
        env.update(
            ETCD_ENDPOINTS=endpoints,
            DYN_DISCOVERY_BACKEND="etcd",
            DYN_REQUEST_PLANE="tcp",
            DYN_EVENT_PLANE="zmq",
            DYN_TCP_RPC_HOST=self._worker.ip,
            DYN_TCP_RESPONSE_STREAM_HOST=self._worker.ip,
            DYN_EVENT_PLANE_HOST=self._worker.ip,
        )
        return env

    def _build_command_args(
        self, entrypoint: Optional[List[str]] = None
    ) -> Tuple[List[str], List[str]]:
        _, prefix = discovery_settings()
        instance = self._model_instance
        managed = [
            "--namespace",
            discovery_namespace(prefix, instance.model_id, instance.group_id),
        ]
        if instance.role == RoleNameEnum.ROUTER:
            args, injected = super()._build_command_args(entrypoint=entrypoint)
            return args + managed, injected + managed
        if instance.role not in (RoleNameEnum.PREFILL, RoleNameEnum.DECODE):
            raise ValueError("Dynamo requires a Prefill, Decode, or Frontend role.")
        if not self._model_path:
            raise ValueError("Dynamo requires a resolved model path.")
        engine_entry = ["-m", "dynamo.vllm"]
        mode = getattr(self._model.disaggregation, "mode", None)
        if instance.role == RoleNameEnum.PREFILL and mode == DYNAMO_LMCACHE_MODE:
            # A missing CUDA extension otherwise falls back to torch and may
            # report ready, then fail on the first HND cache operation.
            probe = (
                "import os, sys, torch, lmcache.cuda_ops; "
                "from lmcache.integration.vllm.vllm_v1_adapter "
                "import LMCacheConnectorV1Impl; "
                "os.execv(sys.executable, [sys.executable, '-m', 'dynamo.vllm', "
                "*sys.argv[1:]])"
            )
            engine_entry = ["-c", probe]
        managed = [
            *engine_entry,
            "--model",
            str(self._model_path),
            "--served-model-name",
            instance.model_name,
            *managed,
            *self._pd_arguments(),
        ]
        parameters = self._flatten_backend_param()
        if (
            find_last_parameter(parameters, ["gpu-memory-utilization"], tokenized=True)
            is None
        ):
            managed.extend(
                ["--gpu-memory-utilization", str(DYNAMO_GPU_MEMORY_UTILIZATION)]
            )
        return managed + parameters, managed
