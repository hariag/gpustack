"""Dynamo vLLM and SGLang P/D on the standard host-network workload path."""

import hashlib
import os
from typing import Dict, List, Optional, Tuple

import requests

from tokenflash.observability.tracing import (
    allows_managed_engine_tracing,
    set_engine_trace_instance,
    set_engine_trace_service_name,
)
from tokenflash.schemas.models import ModelInstanceDeploymentMetadata, RoleNameEnum
from tokenflash.utils.command import find_last_parameter
from tokenflash.utils.dynamo import (
    DYNAMO_ENDPOINTS_ENV,
    DYNAMO_LMCACHE_MODE,
    DYNAMO_PREFIX_ENV,
    DYNAMO_SGLANG_IMAGE,
    DYNAMO_SGLANG_MODE,
    DYNAMO_STOCK_VLLM_IMAGE,
    DYNAMO_TRUSTED_LMCACHE_TRACE_IMAGE_ENV,
    DYNAMO_VERSION,
    dynamo_discovery_settings,
    dynamo_engine_entry,
    dynamo_memory_tuning,
    is_trusted_dynamo_lmcache_trace_image,
)
from tokenflash.worker.backends.custom import CustomServer


def discovery_settings() -> Tuple[str, str]:
    """Return platform-managed coordinates; never take them from a deployment."""
    return dynamo_discovery_settings(
        os.environ.get(DYNAMO_ENDPOINTS_ENV, ""),
        os.environ.get(DYNAMO_PREFIX_ENV, ""),
    )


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
    def _create_workload(
        self,
        deployment_metadata: ModelInstanceDeploymentMetadata,
        command: Optional[List[str]],
        command_args: List[str],
        env: Dict[str, str],
    ):
        return super()._create_workload(
            deployment_metadata,
            command,
            command_args + self._managed_trace_arguments(command_args, env),
            env,
        )

    def _managed_trace_arguments(
        self, command_args: List[str], env: Dict[str, str]
    ) -> List[str]:
        endpoint = self._config._local_trace_proxy_endpoint
        if not endpoint or not endpoint.startswith("127.0.0.1:"):
            return []
        if self._engine_trace_endpoint() != endpoint:
            return []
        if env.get("PYPI_PACKAGES_INSTALL") or not allows_managed_engine_tracing(env):
            return []
        if env.get("OTEL_EXPORT_ENABLED", "").strip().lower() in {
            "1",
            "true",
            "on",
            "yes",
        }:
            return []
        instance = self._model_instance
        mode = getattr(self._model.disaggregation, "mode", None)
        sglang = mode == DYNAMO_SGLANG_MODE
        image, _ = self._resolve_image()
        frontend = instance.role == RoleNameEnum.ROUTER
        if frontend:
            expected_image = (
                f"nvcr.io/nvidia/ai-dynamo/dynamo-frontend:{DYNAMO_VERSION}"
            )
        elif instance.role in (RoleNameEnum.PREFILL, RoleNameEnum.DECODE):
            expected_image = DYNAMO_SGLANG_IMAGE if sglang else DYNAMO_STOCK_VLLM_IMAGE
        else:
            return []
        if image != expected_image and not self._trusted_lmcache_prefill(
            image, mode, instance.role
        ):
            return []
        options = {arg.partition("=")[0] for arg in command_args}
        if options & {"--config", "--otlp-traces-endpoint", "--enable-trace"}:
            return []
        # Dynamo creates/propagates W3C context with local JSONL instrumentation
        # even without the native Rust exporter. That exporter lacks the
        # resource identity required by the Worker trace proxy in this release.
        env["DYN_LOGGING_JSONL"] = "1"
        env.setdefault("DYN_LOGGING_CONSOLE_FORMAT", "readable")
        if frontend:
            return []
        self._set_engine_trace_headers(env)
        backend = "sglang" if sglang else "vllm"
        set_engine_trace_service_name(env, backend, instance.role)
        set_engine_trace_instance(
            env, instance.id, instance.name, instance.model_id, instance.role
        )
        arguments = ["--otlp-traces-endpoint", endpoint]
        if sglang:
            arguments.append("--enable-trace")
        return arguments

    @staticmethod
    def _trusted_lmcache_prefill(image: str, mode: Optional[str], role: str) -> bool:
        return (
            mode == DYNAMO_LMCACHE_MODE
            and role == RoleNameEnum.PREFILL
            and is_trusted_dynamo_lmcache_trace_image(
                image, os.environ.get(DYNAMO_TRUSTED_LMCACHE_TRACE_IMAGE_ENV, "")
            )
        )

    def _get_configured_env(self, is_distributed: bool = False) -> Dict[str, str]:
        env = super()._get_configured_env(is_distributed=is_distributed)
        endpoints, _ = discovery_settings()
        # Keep the Worker settings out of the container except for the exact
        # values needed by the Dynamo control plane.
        env.pop(DYNAMO_ENDPOINTS_ENV, None)
        env.pop(DYNAMO_PREFIX_ENV, None)
        env.pop(DYNAMO_TRUSTED_LMCACHE_TRACE_IMAGE_ENV, None)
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
        mode = getattr(self._model.disaggregation, "mode", None)
        engine_entry = dynamo_engine_entry(mode, instance.role)
        managed = [
            *engine_entry,
            "--model-path" if mode == DYNAMO_SGLANG_MODE else "--model",
            str(self._model_path),
            "--served-model-name",
            instance.model_name,
            *managed,
            *self._pd_arguments(),
        ]
        parameters = self._flatten_backend_param()
        flag, fraction = dynamo_memory_tuning(mode)
        if find_last_parameter(parameters, [flag], tokenized=True) is None:
            managed.extend([f"--{flag}", str(fraction)])
        return managed + parameters, managed
