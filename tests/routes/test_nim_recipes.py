from hashlib import sha256
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock

import pytest

from tokenflash.api.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from tokenflash.routes import nim_recipes as routes
from tokenflash.schemas.nim_recipes import NimRecipeInput, NimRecipeState
from tokenflash.server.nim_recipes import check_nim_binding
from tokenflash.worker.nim_recipes import prepare_nim_launch


def context(owner=12, user=3):
    return Obj(current_principal_id=owner, user=Obj(id=user), is_platform_admin=True)


def recipe(content="config:\n  tensor_parallel_size: 2\n", **kwargs):
    return NimRecipeInput(
        name="qwen-tp2", version="1.0", engine="vllm", content=content, **kwargs
    )


def model(spec=None, mode="vllm"):
    env = {"TOKENFLASH_NIM_MODE": mode, "NIM_MODEL_PATH": "{{model_path}}"}
    if spec:
        env.update(
            TOKENFLASH_NIM_RECIPE_ID=spec.id, TOKENFLASH_NIM_RECIPE_SHA256=spec.digest
        )
    return Obj(
        name="tf-qwen",
        backend="Custom",
        image_name="nvcr.io/nim/vendor/test:1.2",
        env=env,
        owner_principal_id=12,
        cluster_id=20,
        id=8,
        deleted_at=None,
    )


@pytest.mark.parametrize("profile", ["../profile", "a b", "a\nb", "x" * 257, ""])
def test_nim_profile_is_an_identifier(profile):
    from tokenflash.server.nim_recipes import validate_runtime

    spec = model()
    spec.env["NIM_MODEL_PROFILE"] = profile
    with pytest.raises(BadRequestException) as exc:
        validate_runtime(spec)
    assert "profile" in exc.value.message
    for valid in ("a" * 64, "sglang-bf16-tp1-throughput-2gb"):
        spec.env["NIM_MODEL_PROFILE"] = valid
        validate_runtime(spec)


def fake_session():
    rows = {}
    session = Obj(
        get=AsyncMock(side_effect=lambda cls, key, **kw: rows.get(key)),
        add=Mock(side_effect=lambda row: rows.update({row.key: row})),
        commit=AsyncMock(),
        rollback=AsyncMock(),
    )
    return session, rows


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,image",
    [
        ("vllm", "public/nim-base-container/vllm-model-free-nim:3.0.4"),
        ("sglang", "public/nvidia/sglang-model-free-nim:2.1.9"),
    ],
)
async def test_nim_private_mirror_keeps_image_command(mode, image):
    from tokenflash.worker.backends.custom import CustomServer

    selected = model(mode=mode)
    selected.image_name = "tgcr-gz.turing-agi.com/" + image
    await check_nim_binding(None, selected, 12)
    launch = Obj(_model=selected)
    assert CustomServer._build_command_args(launch) == ([], [])
    selected.env["TOKENFLASH_NIM_MODE"] = "dedicated"
    with pytest.raises(BadRequestException):
        await check_nim_binding(None, selected, 12)


@pytest.mark.asyncio
async def test_nim_list_excludes_documents_and_another_users_temporary_upload():
    session, rows = fake_session()
    await routes.create_nim_recipe(session, context(), recipe())
    await routes.create_nim_recipe(session, context(user=55), recipe(temporary=True))
    data = [(r.value["metadata"], r.suspended, r.updated_by) for r in rows.values()]
    session.execute = AsyncMock(return_value=Obj(all=lambda: data))
    result = await routes.list_nim_recipes(session, context())
    assert result.owner_principal_id == 12
    assert len(result.items) == 1
    assert "content" not in result.items[0].model_dump()


@pytest.mark.parametrize(
    "content",
    [
        "[]",
        "a: []\n---\nb: 2",
        "a: &x [*x]",
        "a: 1\na: 2",
        "a: !tag bad",
        "config:\n  NGC_API_KEY: hidden-value",
        "ENV:\n  NIM_SERVER_PORT: 8000",
        "config:\n  served_model_name: another",
        "model-path: /unmanaged",
        "config:\n  port: 8001",
        'path: "{{ env.SECRET }}"',
        "a: [",
        "a: {}",
        "  ",
    ],
)
@pytest.mark.asyncio
async def test_invalid_document_is_rejected_without_echo(content):
    with pytest.raises(BadRequestException) as exc:
        await routes.validate_nim_recipe(context(), recipe(content))
    assert "hidden-value" not in str(exc.value)


@pytest.mark.asyncio
async def test_nim_published_version_is_immutable_scoped_and_can_be_retired():
    session, rows = fake_session()
    draft = recipe()
    preview = await routes.validate_nim_recipe(context(), draft)
    assert not rows and preview.digest == sha256(draft.content.encode()).hexdigest()
    saved = await routes.create_nim_recipe(session, context(), draft)
    assert saved.id == preview.id
    with pytest.raises(ConflictException):
        await routes.create_nim_recipe(session, context(), recipe("other: true"))
    assert (
        await routes.get_nim_recipe(session, context(), saved.id)
    ).content == draft.content
    with pytest.raises(NotFoundException):
        await routes.get_nim_recipe(session, context(owner=90), saved.id)
    await check_nim_binding(session, model(saved), 12, actor_id=3)
    await routes.set_nim_recipe_state(
        session, context(), saved.id, NimRecipeState(disabled=True)
    )
    with pytest.raises(BadRequestException):
        await check_nim_binding(session, model(saved), 12, actor_id=3)


@pytest.mark.asyncio
async def test_nim_rejects_expired_or_unauthorized_binding():
    session, _ = fake_session()
    saved = await routes.create_nim_recipe(session, context(), recipe(temporary=True))
    with pytest.raises(NotFoundException):
        await routes.get_nim_recipe(session, context(user=5), saved.id)
    with pytest.raises(BadRequestException):
        await check_nim_binding(session, model(saved), 12, actor_id=5)
    for mode in ["dedicated", "sglang", "anything"]:
        with pytest.raises(BadRequestException):
            await check_nim_binding(session, model(saved, mode), 12, actor_id=3)
    spoofed = model(saved)
    spoofed.env["TOKENFLASH_NIM_RECIPE_SHA256"] = "0" * 64
    with pytest.raises(BadRequestException):
        await check_nim_binding(session, spoofed, 12, actor_id=3)


@pytest.mark.asyncio
async def test_worker_retrieval_requires_current_instance_assignment(monkeypatch):
    session, _ = fake_session()
    saved = await routes.create_nim_recipe(session, context(), recipe())
    mi = Obj(
        id=10,
        model_id=8,
        cluster_id=20,
        worker_id=11,
        owner_principal_id=12,
        deleted_at=None,
        draining_since=None,
        restart_count=1,
    )
    monkeypatch.setattr(routes.ModelInstance, "one_by_id", AsyncMock(return_value=mi))
    monkeypatch.setattr(routes.Model, "one_by_id", AsyncMock(return_value=model(saved)))
    monkeypatch.setattr(routes, "assert_resource_visible", Mock())
    ctx = context()
    ctx.user.kind = routes.PrincipalType.SYSTEM
    ctx.user.worker = Obj(id=11, cluster_id=20, deleted_at=None, system_principal_id=3)
    assert (
        await routes.get_instance_nim_recipe(session, ctx, mi.id, 1)
    ).digest == saved.digest
    with pytest.raises(ConflictException):
        await routes.get_instance_nim_recipe(session, ctx, mi.id, 9)
    ctx.user.worker.id = 99
    with pytest.raises(ForbiddenException):
        await routes.get_instance_nim_recipe(session, ctx, mi.id, 1)


@pytest.mark.asyncio
async def test_worker_verifies_body_publishes_readonly_and_fails_closed(tmp_path):
    saved = await routes.validate_nim_recipe(context(), recipe())
    client = Mock()
    response = client.http_client.get_httpx_client.return_value.get.return_value
    response.is_error = False
    response.json.return_value = saved.model_dump(mode="json")
    instance = Obj(id=10, restart_count=0, model_id=8, ports=[19735, 19748])
    env, mounts = {}, []

    def launch():
        prepare_nim_launch(
            client,
            model(saved),
            instance,
            tmp_path,
            "/weights/qwen",
            19735,
            env,
            mounts,
        )

    launch()
    assert env["NIM_MODEL_PATH"] == "/weights/qwen"
    assert env["NIM_HTTP_API_PORT"] == "19735"
    assert env["NIM_SERVER_PORT"] == "19735"
    assert env["NIM_BACKEND_PORT"] == "19748"
    assert env["NIM_SERVED_MODEL_NAME"] == "tf-qwen"
    assert env["NIM_CONFIG_FILE"] == "/opt/tokenflash/recipes/recipe.yaml"
    assert len(mounts) == 1 and mounts[0].mode.name == "ROX"
    path = next(tmp_path.rglob("recipe.yaml"))
    assert path.read_bytes() == saved.content.encode()
    assert path.stat().st_mode & 0o222 == 0
    mounts.clear()
    response.json.return_value["content"] = "different: true"
    with pytest.raises(ValueError):
        launch()
    assert not mounts


@pytest.mark.parametrize(
    "ports",
    [[], [19735], [19735, 19735], [19749, 19750], [19735, -1], [19735, 65536]],
)
def test_missing_or_conflicting_nim_port_blocks_start(ports):
    with pytest.raises(ValueError, match="port"):
        prepare_nim_launch(
            None, model(), Obj(ports=ports), None, "/weights", 19735, {}, []
        )


@pytest.mark.asyncio
async def test_model_free_runtime_cannot_skip_binding_by_omitting_or_nesting_env():
    spec = model()
    spec.roles = [Obj(env=spec.env)]
    spec.env = {}
    with pytest.raises(BadRequestException):
        await check_nim_binding(None, spec, 12)
    image = "mirror.example/nvidia/vllm-model-free-nim:3.0.4"
    spec.roles = [Obj(image_name=image)]
    with pytest.raises(BadRequestException):
        await check_nim_binding(None, spec, 12)
    spec.roles = None
    spec.image_name = image
    with pytest.raises(BadRequestException):
        await check_nim_binding(None, spec, 12)


@pytest.mark.asyncio
async def test_import_revalidates_after_preview_transaction_ends(monkeypatch):
    from tokenflash.routes import models

    session, rows = fake_session()
    saved = await routes.create_nim_recipe(session, context(), recipe())
    session.get.reset_mock()
    spec = model(saved)
    await check_nim_binding(session, spec, 12, actor_id=3)
    row = next(iter(rows.values()))
    session.rollback.side_effect = lambda: setattr(row, "suspended", True)
    item = models._ImportItem(
        Obj(action=models.DeploymentActionEnum.CREATE, index=0, name=spec.name),
        spec,
        None,
        None,
    )
    write = AsyncMock()
    monkeypatch.setattr(models, "_persist_model_create", write)
    with pytest.raises(BadRequestException) as exc:
        await models._persist_deployments(session, [item], 12, context())
    assert "disabled" in exc.value.message
    assert session.get.await_count == 2
    assert session.get.await_args.kwargs["with_for_update"]
    write.assert_not_awaited()


@pytest.mark.asyncio
async def test_evaluation_checks_each_artifact_before_cache_lookup(monkeypatch):
    from tokenflash.routes import model_evaluations as evaluations
    from tokenflash.schemas.model_evaluations import ModelEvaluationResult

    session, _ = fake_session()
    private = await routes.create_nim_recipe(session, context(), recipe(temporary=True))
    unsafe = model()
    unsafe.env["NIM_BACKEND_PORT"] = "8001"
    invalid = Obj(env={"TOKENFLASH_SOURCE_REVISION": "main"})
    valid = model()
    payload = Obj(
        model_specs=[invalid, valid, model(private), unsafe],
        cluster_id=20,
        replacement_model_id=None,
        include_placement=False,
    )
    cluster = Obj(owner_principal_id=12, id=20)
    monkeypatch.setattr(
        evaluations.Cluster, "one_by_id", AsyncMock(return_value=cluster)
    )
    monkeypatch.setattr(evaluations, "assert_cluster_visible", Mock())
    monkeypatch.setattr(evaluations, "tenant_stream_filter", Mock())
    evaluate = AsyncMock(return_value=[ModelEvaluationResult()])
    monkeypatch.setattr(evaluations, "evaluate_models", evaluate)
    request = Obj(app=Obj(state=Obj(server_config=None)))
    result = await evaluations.create_model_evaluation(
        request, session, context(user=7), payload
    )
    assert evaluate.await_args.kwargs["model_specs"] == [valid]
    assert [r.compatible for r in result.results] == [False, True, False, False]
    assert "not available" in result.results[2].compatibility_messages[0]


@pytest.mark.asyncio
async def test_model_free_admission_uses_effective_tenant_and_fixed_snapshot():
    from tokenflash.routes.models import validate_model_in
    from tokenflash.schemas.model_sets import ModelSpec
    from tokenflash.schemas.models import Model, ModelCreate, ModelUpdate

    session, _ = fake_session()
    saved = await routes.create_nim_recipe(session, context(), recipe(temporary=True))
    payload = dict(
        name="tf-qwen",
        backend="Custom",
        image_name="mirror.example/nvidia/vllm-model-free-nim:3.0.4",
        source="model_scope",
        model_scope_model_id="vendor/model",
        env={**model(saved).env, "TOKENFLASH_SOURCE_REVISION": "a" * 40},
        owner_principal_id=12,
        distributed_inference_across_workers=False,
    )
    for schema in (ModelCreate, ModelSpec):
        spec = schema.model_validate(payload)
        await validate_model_in(
            session, spec, owner_principal_id=12, backend_families={}, nim_actor_id=3
        )
        with pytest.raises(BadRequestException) as exc:
            await validate_model_in(
                session,
                spec,
                owner_principal_id=13,
                backend_families={},
                nim_actor_id=3,
            )
        assert "not available" in exc.value.message
    stored = Model(id=8, **payload)
    for overrides in (
        {"NIM_BACKEND_PORT": "8001"},
        {"TOKENFLASH_SOURCE_REVISION": "main"},
        {"TOKENFLASH_NIM_RECIPE_SHA256": "0" * 64},
    ):
        changed = ModelUpdate.model_validate(
            {**payload, "env": {**payload["env"], **overrides}}
        )
        with pytest.raises(BadRequestException):
            await validate_model_in(
                session, changed, stored=stored, backend_families={}, nim_actor_id=3
            )
