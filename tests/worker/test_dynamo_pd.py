"""Exercise the UI draft contract, bound plan and Worker launch together."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gpustack.api.exceptions import BadRequestException
from gpustack.schemas.inference_backend import get_built_in_backend
from gpustack.schemas.model_revisions import PDExecutionConfig
from gpustack.schemas.models import ModelCreate, ModelPublic, role_effective_model
from gpustack.server.pd.mode_resolver import (
    resolution_can_commit,
    resolve_pd_deployment,
    resolve_pd_mode,
)
from gpustack.utils.dynamo import DYNAMO_ENDPOINTS_ENV, DYNAMO_PREFIX_ENV
from gpustack.validation.pd import _validate_legacy_pd_options
from gpustack.validation.pd.roles import validate_roles
from gpustack.worker.backends.dynamo import (
    DynamoServer,
    discovery_namespace,
    discovery_settings,
    frontend_has_model,
)
from gpustack.worker.pd_execution import project_pd_execution_model
from gpustack.worker.pd_injection import render_pd_injection
from gpustack.worker.pd_router import render_router


def _draft(**overrides):
    return ModelCreate.model_validate(
        {
            "name": "qwen-pd",
            "source": "local_path",
            "local_path": "/models/Qwen 0.6B",
            "backend": "Dynamo",
            "disaggregation": {"mode": "dynamo-nixl"},
            "roles": [{"name": name} for name in ("prefill", "decode", "router")],
            **overrides,
        }
    )


def _resolve(model, vendors=None):
    return resolve_pd_deployment(
        model,
        {"nvidia"} if vendors is None else vendors,
        {backend.backend_name: backend for backend in get_built_in_backend()},
        {},
        router_platforms={"linux/amd64"},
    )


@pytest.fixture
def etcd(monkeypatch):
    monkeypatch.setenv(DYNAMO_ENDPOINTS_ENV, "http://etcd.test:2379")
    monkeypatch.setenv(DYNAMO_PREFIX_ENV, "site-a")


def test_catalog_and_plan_bind_all_three_roles():
    resolution = resolve_pd_mode("Dynamo", {"nvidia"})
    assert resolution.mode == "dynamo-nixl"
    assert not next(o for o in resolution.options if o.name == "custom").eligible
    assert resolve_pd_mode("Dynamo", {"amd"}).mode is None
    draft = _draft()
    result = _resolve(draft)
    assert resolution_can_commit(result), result.reasons
    assert result.plan.router == "Dynamo Frontend"
    assert set(result.plan.roles) == {"prefill", "decode", "router"}
    assert result.plan.roles["prefill"].backend_version == "1.7.1"
    assert result.plan.roles["prefill"].pull_reference == (
        "nvcr.io/nvidia/ai-dynamo/vllm-runtime:1.7.1"
    )
    assert result.plan.roles["decode"].pull_reference == (
        result.plan.roles["prefill"].pull_reference
    )
    assert result.plan.roles["router"].pull_reference == (
        "nvcr.io/nvidia/ai-dynamo/dynamo-frontend:1.7.1"
    )
    with pytest.raises(BadRequestException) as error:
        _validate_legacy_pd_options(draft)
    assert "versioned execution plan" in error.value.message


@pytest.mark.parametrize(
    "overrides",
    [
        {"disaggregation": None, "roles": []},
        {"disaggregation": {"mode": "custom"}},
        {"backend": "vLLM"},
        {"roles": [{"name": "prefill"}, {"name": "decode"}]},
        {"env": {"ETCD_ENDPOINTS": "http://untrusted.test:2379"}},
        {"backend_parameters": ["--namespace other"]},
        {"backend_parameters": ["--tensor-parallel-size=2"]},
        {"backend_version": "1.3.0"},
        {"run_command": "unmanaged"},
    ],
)
def test_admission_refuses_misrouted_or_unexecutable_drafts(overrides):
    with pytest.raises(BadRequestException):
        validate_roles(_draft(**overrides))


def test_bound_role_render_and_worker_command(etcd):
    draft = _draft()
    result = _resolve(draft)
    spec = draft.model_dump(mode="json")
    record = ModelPublic.model_validate(
        {
            **spec,
            "id": 17,
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-01T00:00:00Z",
        }
    )
    model = project_pd_execution_model(
        record, PDExecutionConfig(revision=1, spec=spec, plan=result.plan)
    )
    router = render_router(
        model._frozen_pd_mode,
        {
            "runner_image": result.plan.roles["router"].pull_reference,
            "worker_ip": "192.0.2.20",
            "port": 30100,
        },
        {},
    )
    assert router.command[:3] == ["python3", "-m", "dynamo.frontend"]
    assert router.command[router.command.index("--http-port") + 1] == "30100"
    assert "--prefill" not in router.command and "--decode" not in router.command

    for i, role in enumerate(("prefill", "decode")):
        port = 30110 + i * 10
        instance = SimpleNamespace(
            role=role,
            model_id=17,
            model_name="qwen-pd",
            group_id="group-a",
            port=port,
            named_ports={
                key: SimpleNamespace(base=band, count=1)
                for key, band in (
                    ("kv_side_channel", port + 1),
                    ("kv_events", port + 2),
                    ("dynamo_rpc", port + 3),
                )
            },
        )
        injection = render_pd_injection(
            model, instance, {"worker_ip": "192.0.2.20", "port": port}
        )
        assert injection.env["DYN_SYSTEM_PORT"] == str(port)
        assert injection.env["DYN_TCP_RPC_PORT"] == str(port + 3)
        assert injection.env["VLLM_NIXL_SIDE_CHANNEL_PORT"] == str(port + 1)

        launcher = object.__new__(DynamoServer)
        launcher._model_instance = instance
        launcher._model_path = draft.local_path
        launcher._model = role_effective_model(model, role)
        launcher._pd_arguments = Mock(return_value=injection.args)
        launcher._flatten_backend_param = lambda: ["--max-num-seqs", "16"]
        args, injected = launcher._build_command_args(["python3"])
        assert args[:6] == [
            "-m",
            "dynamo.vllm",
            "--model",
            draft.local_path,
            "--served-model-name",
            draft.name,
        ]
        assert args[args.index("--disaggregation-mode") + 1] == role
        connector = json.loads(args[args.index("--kv-transfer-config") + 1])
        assert connector["kv_connector"] == "NixlConnector"
        assert connector["kv_role"] == "kv_both"
        assert args[args.index("--namespace") + 1] == discovery_namespace(
            "site-a", 17, "group-a"
        )
        assert args[-2:] == ["--max-num-seqs", "16"]
        assert "--max-num-seqs" not in injected


def test_discovery_config_fails_closed_and_scope_changes(etcd, monkeypatch):
    assert discovery_settings() == ("http://etcd.test:2379", "site-a")
    first = discovery_namespace("site-a", 17, "group-a")
    assert first != discovery_namespace("site-a", 17, "group-b")
    assert first != discovery_namespace("site-a", 18, "group-a")
    assert first != discovery_namespace("site-b", 17, "group-a")
    monkeypatch.setenv(DYNAMO_ENDPOINTS_ENV, "http://name:secret@etcd.test:2379")
    with pytest.raises(ValueError, match=DYNAMO_ENDPOINTS_ENV) as error:
        discovery_settings()
    assert "secret" not in str(error.value)


def test_frontend_requires_the_exact_registered_model(monkeypatch):
    http = Mock(return_value=Mock(status_code=200))
    monkeypatch.setattr("gpustack.worker.backends.dynamo.requests.get", http)
    for data in ([], [{"id": "another-model"}], [{"id": "qwen-pd"}]):
        http.return_value.json.return_value = {"data": data}
        assert frontend_has_model("192.0.2.20", 30100, "qwen-pd", 1) is (
            data == [{"id": "qwen-pd"}]
        )
    http.assert_called_with(
        "http://192.0.2.20:30100/v1/models", timeout=1, allow_redirects=False
    )
