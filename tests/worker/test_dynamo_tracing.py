"""Dynamo forwards W3C context without exporting unscoped native Rust spans."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)

from tokenflash.observability.trace_proxy import (
    TRACE_HEADERS_ENV,
    authorize_local_traces,
)
from tokenflash.utils.dynamo import (
    DYNAMO_LMCACHE_MODE,
    DYNAMO_SGLANG_IMAGE,
    DYNAMO_SGLANG_MODE,
    DYNAMO_STOCK_VLLM_IMAGE,
    DYNAMO_TRUSTED_LMCACHE_TRACE_IMAGE_ENV,
    DYNAMO_VERSION,
)
from tokenflash.worker.backends.dynamo import DynamoServer

PROXY = "127.0.0.1:43199"
WORKER_HEADERS = {"authorization": "test-only-fake-worker-credential"}


def _launcher(role, mode, image, *, local=PROXY, external=None, disabled=False):
    launcher = object.__new__(DynamoServer)
    launcher._model = SimpleNamespace(disaggregation=SimpleNamespace(mode=mode), env={})
    launcher._model_spec = SimpleNamespace(
        env={"TOKENFLASH_DISABLE_ENGINE_TRACING": "true"} if disabled else {}
    )
    launcher._model_instance = SimpleNamespace(
        role=role, id=21, model_id=11, name="model-21"
    )
    launcher._config = SimpleNamespace(
        _local_trace_proxy_endpoint=local,
        effective_trace_otlp_endpoint=local or external,
    )
    launcher._clientset = SimpleNamespace(headers=WORKER_HEADERS)
    launcher._resolve_image = Mock(return_value=(image, DYNAMO_VERSION))
    return launcher


@pytest.mark.parametrize("role", ["prefill", "decode"])
@pytest.mark.parametrize(
    "mode,image,engine,flags",
    [
        ("dynamo-nixl", DYNAMO_STOCK_VLLM_IMAGE, "vllm", []),
        (DYNAMO_SGLANG_MODE, DYNAMO_SGLANG_IMAGE, "sglang", ["--enable-trace"]),
    ],
)
def test_engine_connects_to_scoped_worker_proxy(role, mode, image, engine, flags):
    launcher = _launcher(role, mode, image)
    env = {}
    assert launcher._managed_trace_arguments([], env) == [
        "--otlp-traces-endpoint",
        PROXY,
        *flags,
    ]
    assert env["DYN_LOGGING_JSONL"] == "1"
    assert env["DYN_LOGGING_CONSOLE_FORMAT"] == "readable"
    assert "OTEL_EXPORT_ENABLED" not in env
    assert env["OTEL_SERVICE_NAME"] == f"{engine}.{role}"
    assert "test-only-fake-worker-credential" not in env[TRACE_HEADERS_ENV]

    batch = ExportTraceServiceRequest()
    attributes = batch.resource_spans.add().resource.attributes
    for item in env["OTEL_RESOURCE_ATTRIBUTES"].split(","):
        key, value = item.split("=", 1)
        attributes.add(key=key).value.string_value = value
    token = env[TRACE_HEADERS_ENV].split("=", 1)[1]
    authorize_local_traces(batch.SerializeToString(), token, WORKER_HEADERS)
    attributes[0].value.string_value = "999"
    with pytest.raises(ValueError, match="match its capability"):
        authorize_local_traces(batch.SerializeToString(), token, WORKER_HEADERS)


def test_frontend_only_propagates_context():
    launcher = _launcher(
        "router",
        "dynamo-nixl",
        f"nvcr.io/nvidia/ai-dynamo/dynamo-frontend:{DYNAMO_VERSION}",
    )
    env = {}
    assert launcher._managed_trace_arguments([], env) == []
    assert env == {
        "DYN_LOGGING_JSONL": "1",
        "DYN_LOGGING_CONSOLE_FORMAT": "readable",
    }


@pytest.mark.parametrize(
    "image,kwargs,command_args,env",
    [
        (DYNAMO_STOCK_VLLM_IMAGE, {"disabled": True}, [], {}),
        (DYNAMO_STOCK_VLLM_IMAGE, {"local": None, "external": "tempo:4317"}, [], {}),
        (DYNAMO_STOCK_VLLM_IMAGE, {"local": "tempo:4317"}, [], {}),
        ("private/derived-image:1", {}, [], {}),
        (DYNAMO_STOCK_VLLM_IMAGE, {}, ["--otlp-traces-endpoint=existing"], {}),
        (DYNAMO_STOCK_VLLM_IMAGE, {}, [], {"OTEL_EXPORT_ENABLED": "yes"}),
        (
            DYNAMO_STOCK_VLLM_IMAGE,
            {},
            [],
            {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://existing:4317"},
        ),
    ],
)
def test_unmanaged_configurations_get_no_credentials_or_flags(
    image, kwargs, command_args, env
):
    launcher = _launcher("prefill", "dynamo-nixl", image, **kwargs)
    original = env.copy()
    assert launcher._managed_trace_arguments(command_args, env) == []
    assert env == original


PIN = "registry.example.test/team/dynamo-lmcache@sha256:" + "a" * 64


@pytest.mark.parametrize(
    "role,mode,image,owner_pin,model_env,eligible",
    [
        ("prefill", DYNAMO_LMCACHE_MODE, PIN, PIN, {}, True),
        ("prefill", DYNAMO_LMCACHE_MODE, PIN, "", {}, False),
        ("decode", DYNAMO_LMCACHE_MODE, PIN, PIN, {}, False),
        ("prefill", "dynamo-nixl", PIN, PIN, {}, False),
        (
            "prefill",
            DYNAMO_LMCACHE_MODE,
            PIN.replace("a" * 64, "b" * 64),
            PIN,
            {},
            False,
        ),
        (
            "prefill",
            DYNAMO_LMCACHE_MODE,
            "admin/derived:1",
            "admin/derived:1",
            {},
            False,
        ),
        (
            "prefill",
            DYNAMO_LMCACHE_MODE,
            PIN,
            "",
            {DYNAMO_TRUSTED_LMCACHE_TRACE_IMAGE_ENV: PIN},
            False,
        ),
        (
            "prefill",
            DYNAMO_LMCACHE_MODE,
            PIN,
            PIN,
            {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://untrusted.test:4317"},
            False,
        ),
    ],
)
def test_lmcache_trace_requires_exact_worker_owned_digest(
    monkeypatch, role, mode, image, owner_pin, model_env, eligible
):
    monkeypatch.setenv(DYNAMO_TRUSTED_LMCACHE_TRACE_IMAGE_ENV, owner_pin)
    launcher = _launcher(role, mode, image)
    env = dict(model_env)
    arguments = launcher._managed_trace_arguments([], env)
    if not eligible:
        assert arguments == []
        assert env == model_env
        return
    assert arguments == ["--otlp-traces-endpoint", PROXY]
    assert env["OTEL_SERVICE_NAME"] == "vllm.prefill"
    assert "test-only-fake-worker-credential" not in env[TRACE_HEADERS_ENV]
