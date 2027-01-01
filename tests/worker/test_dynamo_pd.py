"""Exercise the UI draft contract, bound plan and Worker launch together."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tokenflash.api.exceptions import BadRequestException
from tokenflash.schemas.inference_backend import get_built_in_backend
from tokenflash.schemas.model_revisions import PDExecutionConfig
from tokenflash.schemas.models import ModelCreate, ModelPublic, role_effective_model
from tokenflash.server.pd.mode_resolver import (
    resolution_can_commit,
    resolve_pd_deployment,
    resolve_pd_mode,
)
from tokenflash.utils.dynamo import (
    DYNAMO_ENDPOINTS_ENV,
    DYNAMO_PREFIX_ENV,
    dynamo_service_port_range,
)
from tokenflash.validation.pd import _validate_legacy_pd_options
from tokenflash.validation.pd.roles import validate_roles
from tokenflash.worker.backends.dynamo import (
    DynamoServer,
    discovery_namespace,
    discovery_settings,
    frontend_has_model,
)
from tokenflash.worker.pd_execution import project_pd_execution_model
from tokenflash.worker.pd_injection import render_pd_injection
from tokenflash.worker.pd_router import render_router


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
        {"env": {"LMCACHE_REMOTE_URL": "redis://untrusted.test:6379"}},
        {"env": {"TOKENFLASH_DYNAMO_SERVICE_PORT_RANGE": "30001-30100"}},
        {
            "env": {
                "TOKENFLASH_DYNAMO_TRUSTED_LMCACHE_TRACE_IMAGE": (
                    "registry.example.test/dynamo/running@sha256:" + "a" * 64
                )
            }
        },
        {"backend_parameters": ["--namespace other"]},
        {"backend_parameters": ["--tensor-parallel-size=2"]},
        {"backend_version": "1.3.0"},
        {"run_command": "unmanaged"},
    ],
)
def test_admission_refuses_misrouted_or_unexecutable_drafts(overrides):
    with pytest.raises(BadRequestException):
        validate_roles(_draft(**overrides))


@pytest.mark.parametrize("mode", ("dynamo-nixl", "dynamo-nixl-lmcache"))
def test_bound_role_render_and_worker_command(etcd, mode):
    roles = [{"name": name} for name in ("prefill", "decode", "router")]
    if mode.endswith("lmcache"):
        roles[0]["image_name"] = "registry.example.test/dynamo-lmcache:1.7.1"
    draft = _draft(disaggregation={"mode": mode}, roles=roles)
    result = _resolve(draft)
    assert resolution_can_commit(result), result.reasons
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
        if role == "prefill" and mode.endswith("lmcache"):
            assert args[0] == "-c" and "import LMCacheConnectorV1Impl" in args[1]
        else:
            assert args[:2] == ["-m", "dynamo.vllm"]
        assert args[2:6] == [
            "--model",
            draft.local_path,
            "--served-model-name",
            draft.name,
        ]
        assert args[args.index("--disaggregation-mode") + 1] == role
        connector = json.loads(args[args.index("--kv-transfer-config") + 1])
        if mode.endswith("lmcache"):
            assert "--disable-hybrid-kv-cache-manager" in args
            assert connector["kv_load_failure_policy"] == "fail"
            if role == "prefill":
                assert connector["kv_connector"] == "PdConnector"
                assert (
                    connector["kv_connector_module_path"] == "dynamo.vllm.pd_connector"
                )
                assert [
                    (c["kv_connector"], c["kv_role"])
                    for c in connector["kv_connector_extra_config"]["connectors"]
                ] == [
                    ("LMCacheConnectorV1", "kv_both"),
                    ("NixlConnector", "kv_producer"),
                ]
                assert injection.env["LMCACHE_MAX_LOCAL_CPU_SIZE"] == "1"
            else:
                assert connector["kv_connector"] == "NixlConnector"
                assert connector["kv_role"] == "kv_consumer"
                assert not any(k.startswith("LMCACHE_") for k in injection.env)
        else:
            assert connector["kv_connector"] == "NixlConnector"
            assert connector["kv_role"] == "kv_both"
            assert "--disable-hybrid-kv-cache-manager" not in args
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
    monkeypatch.setattr("tokenflash.worker.backends.dynamo.requests.get", http)
    for data in ([], [{"id": "another-model"}], [{"id": "qwen-pd"}]):
        http.return_value.json.return_value = {"data": data}
        assert frontend_has_model("192.0.2.20", 30100, "qwen-pd", 1) is (
            data == [{"id": "qwen-pd"}]
        )
    http.assert_called_with(
        "http://192.0.2.20:30100/v1/models", timeout=1, allow_redirects=False
    )


def test_dynamo_uses_valid_system_port_range_without_affecting_other_backends():
    assert dynamo_service_port_range("40000-40063") == "32000-32767"
    assert dynamo_service_port_range("32510-32610") == "32510-32610"
    assert dynamo_service_port_range("32510-33700") == "32510-32767"
    assert dynamo_service_port_range("40000-40063", "29500-29600") == "29500-29600"
    with pytest.raises(ValueError, match="32767"):
        dynamo_service_port_range("40000-40063", "33000-33100")


def test_lmcache_rejects_stock_prefill_runtime():
    model = _draft(disaggregation={"mode": "dynamo-nixl-lmcache"})
    with pytest.raises(BadRequestException) as err:
        validate_roles(model)
    assert "compatible derived" in err.value.message


def test_sglang_binds_own_runtime_and_port_bands(etcd):
    from tokenflash.server.pd.launch_preview import populate_pd_launch_previews
    from tokenflash.utils.dynamo import DYNAMO_SGLANG_IMAGE

    draft = _draft(
        backend="Dynamo SGLang",
        disaggregation={"mode": "dynamo-sglang-nixl"},
        roles=[
            {"name": "prefill", "backend_parameters": ["--context-length=8192"]},
            {"name": "decode", "backend_parameters": ["--mem-fraction-static", "0.72"]},
            {"name": "router", "backend": "Dynamo Frontend"},
        ],
    )
    validate_roles(draft)
    result = _resolve(draft)
    assert resolution_can_commit(result), result.reasons
    assert resolve_pd_mode("Dynamo SGLang", {"nvidia"}).mode == "dynamo-sglang-nixl"
    assert resolve_pd_mode("Dynamo SGLang", {"amd"}).mode is None
    assert result.plan.roles["router"].backend == "Dynamo Frontend"
    populate_pd_launch_previews(result.plan, draft)
    for role, port in (("prefill", 30100), ("decode", 30120)):
        plan_role = result.plan.roles[role]
        assert plan_role.pull_reference == DYNAMO_SGLANG_IMAGE
        assert plan_role.launch_preview[:4] == [
            "python3",
            "-m",
            "dynamo.sglang",
            "--model-path",
        ]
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
        bands = {
            band: port + i
            for i, band in enumerate(
                ("sgl_bootstrap", "sgl_nccl", "sgl_engine", "dynamo_rpc", "kv_events"),
                1,
            )
        }
        instance = SimpleNamespace(
            role=role,
            model_id=17,
            model_name=draft.name,
            group_id="group-sg",
            port=port,
            named_ports={
                band: SimpleNamespace(base=base, count=1)
                for band, base in bands.items()
            },
        )
        env = render_pd_injection(
            model, instance, {"worker_ip": "192.0.2.20", "port": port}
        )
        launcher = object.__new__(DynamoServer)
        launcher._model_instance = instance
        launcher._model_path = draft.local_path
        launcher._model = role_effective_model(model, role)
        launcher._pd_arguments = Mock(return_value=env.args)
        from tokenflash.utils.command import flatten_to_argv

        launcher._flatten_backend_param = Mock(
            return_value=flatten_to_argv(plan_role.backend_parameters)
        )
        args, _ = launcher._build_command_args(["python3"])

        def value(flag, argv=args):
            return argv[argv.index(flag) + 1]

        assert args[:3] == ["-m", "dynamo.sglang", "--model-path"]
        assert value("--disaggregation-mode") == role
        assert value("--disaggregation-transfer-backend") == "nixl"
        assert value("--disaggregation-bootstrap-port") == str(bands["sgl_bootstrap"])
        assert value("--nccl-port") == str(bands["sgl_nccl"])
        assert value("--port") == str(bands["sgl_engine"])
        assert env.env["DYN_SYSTEM_PORT"] == str(port)
        assert env.env["SGLANG_HOST_IP"] == "192.0.2.20"
        assert value("--mem-fraction-static") == (
            "0.8" if role == "prefill" else "0.72"
        )
        event = json.loads(value("--kv-events-config"))
        assert event["endpoint"] == f'tcp://*:{bands["kv_events"]}'
        assert "--kv-transfer-config" not in args
        assert not any(k.startswith("LMCACHE_") for k in env.env)


@pytest.mark.parametrize(
    "argument",
    [
        "--gpu-memory-utilization=0",
        "--gpu-memory-utilization=nan",
        "--max-model-len",
        "--max-model-len=invalid",
        "--enforce-eager=true",
        "--max-num-seqs 1 junk",
    ],
)
def test_invalid_dynamo_tuning_does_not_make_it_to_a_worker(argument):
    draft = _draft(
        roles=[
            {"name": "prefill", "backend_parameters": [argument]},
            {"name": "decode"},
            {"name": "router"},
        ]
    )
    with pytest.raises(BadRequestException):
        validate_roles(draft)


@pytest.mark.asyncio
async def test_worker_filter_blocks_invalid_discovery_but_not_older_reports():
    from tokenflash.policies.worker_filters.pd_mode_filter import DynamoDiscoveryFilter

    workers = [
        SimpleNamespace(status=SimpleNamespace(dynamo_discovery_configured=value))
        for value in (True, False, None)
    ]
    result, messages = await DynamoDiscoveryFilter().filter(workers)
    assert result == [workers[0], workers[2]]
    assert "Dynamo discovery" in messages[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,role,expected",
    [
        ("dynamo-nixl-lmcache", "prefill", 3),
        ("dynamo-nixl-lmcache", "decode", 2),
        ("dynamo-nixl", "prefill", 2),
    ],
)
async def test_placement_charges_cpu_cache_only_on_lmcache_prefill(
    config, monkeypatch, mode, role, expected
):
    import tokenflash.policies.candidate_selectors.custom_backend_resource_fit_selector as fit
    from tokenflash.policies.resource_view import ResourceView

    draft = _draft(disaggregation={"mode": mode})
    monkeypatch.setattr(fit, "estimate_model_vram", lambda *_: _estimated_vram())

    selector = fit.CustomBackendResourceFitSelector(
        config,
        role_effective_model(draft, role),
        [],
        role=role,
        resource_view=ResourceView(()),
    )
    await selector.select_candidates([])
    assert selector._ram_claim == expected * 1024**3


async def _estimated_vram():
    return 512 * 1024**2
