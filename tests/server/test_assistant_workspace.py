"""Exercise workspace authorization, preference lifespan and read-only skills."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import get_args
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI, Request
from pydantic import ValidationError

from tokenflash.api.auth import SESSION_COOKIE_NAME
from tokenflash.api.exceptions import ConflictException, ForbiddenException
from tokenflash.api.tenant import TenantContext
from tokenflash.routes.assistant import match_assistant_action
from tokenflash.schemas.assistant import AssistantChatRequest, InspectionKind
from tokenflash.schemas.assistant_workspace import (
    Preferences,
    RunInspection,
    SaveMemory,
)
from tokenflash.schemas.principals import OrgRole, PrincipalType
from tokenflash.security import JWTManager
from tokenflash.server import assistant_workspace as aw
from tokenflash.server.assistant import Assistant
from tokenflash.server.assistant_compact import _gpu_inventory, _inventory_query
from tokenflash.server.assistant_findings import Findings
from tokenflash.server.assistant_inspection import _present, direct_check, run_check
from tokenflash.server.assistant_router import _DomainStickinessCache
from tokenflash.server.assistant_runtime import _caller_key
from tokenflash.server.assistant_skills import (
    _health,
    _readiness,
    _replica_readiness,
    _statuses,
)
from tokenflash.server.assistant_tools import (
    _TOOLS,
    ADMIN_ONLY_TOOLS,
    PERSONAL_CHAT_TOOLS,
    OPERATOR_CHAT_TOOLS,
    _chat_permission_error,
    _tool_permission_error,
)


def _ctx(user=1, org=10, role=OrgRole.MEMBER, admin=False, grants=()):
    return TenantContext(
        user=SimpleNamespace(id=user, kind=PrincipalType.USER),
        is_platform_admin=admin,
        current_principal_id=org,
        org_role=role,
        current_is_personal_scope=org == user,
        accessible_cluster_ids=set(grants),
    )


_LOGIN = uuid4().hex


def _request(ctx, app=None, scope=None, sid=_LOGIN):
    app = app or FastAPI()
    app.state.jwt_manager = JWTManager(secret_key=uuid4().hex)
    token = app.state.jwt_manager.create_jwt_token("test", user_id=ctx.user.id, sid=sid)
    workspace = aw.workspace_for(ctx, session_key=sid)
    headers = [
        (b"cookie", (SESSION_COOKIE_NAME + "=" + token).encode()),
        (aw.HEADER.lower().encode(), (scope or workspace.scope).encode()),
        (b"x-tokenflash-source", b"assistant"),
    ]
    if ctx.current_principal_id:
        headers.append((b"x-organization-id", str(ctx.current_principal_id).encode()))
    return Request(
        {
            "type": "http",
            "app": app,
            "headers": headers,
            "method": "POST",
            "state": {"session_authenticated": True},
        }
    )


def _chat(ctx, **kw):
    return AssistantChatRequest(
        conversation_id=uuid4(),
        workspace_scope=aw.workspace_for(ctx, session_key=_LOGIN).scope,
        selection=kw.pop(
            "selection", {"source": "deployment", "model_id": 1, "model": "llm"}
        ),
        messages=[{"role": "user", "content": "hello"}],
        **kw,
    )


def test_workspaces_and_tool_hints_do_not_follow_the_caller_across_role_or_grant_changes():
    cases = [
        _ctx(),
        _ctx(user=2),
        _ctx(org=11),
        _ctx(role=OrgRole.OWNER),
        _ctx(org=1, role=None),
        _ctx(admin=True),
        _ctx(org=None, admin=True, role=None),
        _ctx(grants=[3]),
    ]
    assert len({aw.workspace_for(c).scope for c in cases}) == len(cases)
    keys = [_caller_key(SimpleNamespace(ctx=c)) for c in cases]
    assert len(set(keys)) == len(cases)
    cache = _DomainStickinessCache()
    for key in keys:
        cache.merge((key, "one"), ["optimize"])
    cache.merge((keys[0], "two"), ["deploy"])
    cache.discard(keys[0], "one")
    assert not cache.get((keys[0], "one"))
    assert cache.get((keys[0], "two")) == ("deploy",)
    assert all(cache.get((key, "one")) == ("optimize",) for key in keys[1:])


@pytest.mark.parametrize("ctx", [_ctx(org=None), _ctx(role=None), _ctx(user=0)])
def test_unresolved_workspace_denied(ctx):
    with pytest.raises(ForbiddenException):
        aw.workspace_for(ctx)


def test_non_browser_principals_cannot_read_private_settings():
    ctx = _ctx()
    req = _request(ctx)
    req.state.api_key = SimpleNamespace(id=10)
    with pytest.raises(ForbiddenException):
        aw.browser_workspace(req, ctx)
    ctx.user.kind = PrincipalType.SYSTEM
    with pytest.raises(ForbiddenException):
        aw.workspace_for(ctx)


@pytest.mark.asyncio
async def test_browser_login_binding_survives_refresh_but_not_relogin():
    ctx = _ctx()
    first = _request(ctx)
    original = aw.browser_workspace(first, ctx)
    renewed = _request(ctx, scope=original.scope)
    assert aw.browser_workspace(renewed, ctx) == original
    assert _LOGIN not in original.model_dump_json()
    assert _caller_key(Assistant(renewed, ctx)) == _caller_key(Assistant(first, ctx))
    different = _request(ctx, sid=uuid4().hex)
    assert _caller_key(Assistant(different, ctx)) != _caller_key(Assistant(first, ctx))
    with pytest.raises(ConflictException):
        await aw.prepare_turn(different, ctx, _chat(ctx))
    with pytest.raises(ConflictException):
        aw.browser_workspace(_request(ctx, sid=uuid4().hex, scope=original.scope), ctx)
    unbound = _chat(ctx)
    unbound.workspace_scope = None
    first = Request(
        {"type": "http", "headers": [], "state": {"session_authenticated": True}}
    )
    with pytest.raises(ForbiddenException):
        await aw.prepare_turn(first, ctx, unbound)
    renewed.state.session_authenticated = False
    with pytest.raises(ForbiddenException):
        aw.browser_workspace(renewed, ctx)


def test_split_serving_replica_coverage_and_scale_to_zero():
    roles = [{"name": name, "replicas": 1} for name in ("prefill", "decode", "router")]
    row = {"replicas": 1, "ready_replicas": 3, "roles": roles}
    assert _replica_readiness(row) == (3, 3, 0)
    row["role_status"] = {role["name"]: {"ready": 1} for role in roles}
    assert _replica_readiness(row) == (3, 3, 0)
    row["role_status"]["decode"]["ready"] = 0
    row["role_status"]["router"]["ready"] = 2
    assert _replica_readiness(row) == (3, 2, 1)
    row["replicas"] = 0
    assert _replica_readiness(row) == (0, 0, 3)
    assert _replica_readiness({"replicas": 4, "ready_replicas": 2}) == (4, 2, 0)


@pytest.mark.parametrize(
    "kind", ["routes", "deployments", "clusters", "files", "cache"]
)
def test_empty_skill_results_are_not_presented_as_a_health_ratio(kind):
    out = Findings(zh=True, secrets=())
    render = _statuses if kind in ("files", "cache") else _readiness
    render(out, kind, [])
    assert "暂无可见记录" in out.message()
    assert "0/0" not in out.message()
    assert _present(out, Preferences(style="steps")) == out.message()


def test_component_health_distinguishes_no_inventory_from_an_outage():
    data = {
        "database": {"ok": True},
        "workers": {"ready": 0, "total": 0},
        "model_instances": {"running": 0, "total": 0},
        "event_bus": {"queue_depth": 0, "full_queues": 0},
    }
    zh = Findings(zh=True, secrets=())
    _health(zh, data)
    assert "暂无节点 · 暂无实例" in zh.message() and "0/0" not in zh.message()
    data["workers"]["total"] = 1
    en = Findings(zh=False, secrets=())
    _health(en, data)
    assert "Workers ready 0/1 · no instances" in en.message()
    data["model_instances"]["running"] = 1
    with pytest.raises(ValueError):
        _health(en, data)


def test_steps_for_a_single_skill_keep_the_title_and_all_caveats():
    out = Findings(zh=False, secrets=())
    _readiness(out, "deployments", [{"replicas": 0, "ready_replicas": 1}])
    text = _present(out, Preferences(style="steps"))
    assert text.startswith("**Deployments · scaled to zero**")
    assert "0/0" not in text
    assert "1. Checked 1" in text and "2. 1 ready" in text


def test_interactive_tools_require_an_explicit_tier():
    assert set(_TOOLS) == PERSONAL_CHAT_TOOLS | OPERATOR_CHAT_TOOLS | ADMIN_ONLY_TOOLS
    for ctx, allowed in (
        (_ctx(), PERSONAL_CHAT_TOOLS),
        (_ctx(org=1, role=None, admin=True), PERSONAL_CHAT_TOOLS),
        (_ctx(role=OrgRole.OWNER), PERSONAL_CHAT_TOOLS | OPERATOR_CHAT_TOOLS),
        (_ctx(admin=True), PERSONAL_CHAT_TOOLS | OPERATOR_CHAT_TOOLS),
        (_ctx(org=None, admin=True, role=None), set(_TOOLS)),
    ):
        assert {
            name for name in _TOOLS if not _chat_permission_error(ctx, name)
        } == allowed
        assert _chat_permission_error(ctx, "unclassified")


@pytest.mark.asyncio
async def test_members_do_not_hydrate_infrastructure_or_run_compact_hardware_queries():
    ctx = _ctx()
    owner = Assistant(_request(ctx), ctx)
    chat = _chat(
        ctx,
        context={"resource": "worker", "resource_id": 12, "deployment_id": 8},
        mentions=[{"kind": "worker", "id": 12, "name": "worker"}],
    )
    api = AsyncMock()
    assert not await owner._build_chat_context(api, chat)
    for name in OPERATOR_CHAT_TOOLS | ADMIN_ONLY_TOOLS:
        assert "error" in await owner._execute_tool(api, name, {}, chat)
        assert "error" in await owner.call_stateless_tool(api, name, {})
    assert not api.mock_calls


def test_permissions_are_server_selected():
    member = aw.workspace_for(_ctx())
    assert set(member.skills) == {
        "access",
        "available_models",
        "usage",
        "media",
        "billing",
    }
    assert not member.can_propose
    owner = aw.workspace_for(_ctx(role=OrgRole.OWNER))
    assert (
        owner.can_propose
        and "team_usage" in owner.skills
        and "health" not in owner.skills
    )
    acting = _ctx(admin=True)
    assert "health" not in aw.workspace_for(acting).skills
    assert "billing" not in aw.workspace_for(acting).skills
    assert _tool_permission_error(acting, "query_system_logs")
    platform = _ctx(admin=True, org=None, role=None)
    assert not _tool_permission_error(platform, "query_system_logs")
    assert set(aw.workspace_for(platform).skills) == set(get_args(InspectionKind))


@pytest.mark.asyncio
async def test_confirmation_rechecks_user_space_grants_and_role():
    owner = _ctx(role=OrgRole.OWNER)
    req = _request(owner)
    await match_assistant_action(req, owner)
    for switched in (
        _ctx(),
        _ctx(user=2, role=OrgRole.OWNER),
        _ctx(org=11, role=OrgRole.OWNER),
        _ctx(role=OrgRole.OWNER, grants=[3]),
    ):
        with pytest.raises(ConflictException):
            await match_assistant_action(req, switched)
        with pytest.raises(ConflictException):
            await aw.prepare_turn(req, switched, _chat(owner))
    with pytest.raises(ForbiddenException):
        await match_assistant_action(_request(_ctx()), _ctx())


@pytest.mark.parametrize(
    "payload",
    [
        {"user_id": 5},
        {"principal_id": 3},
        {"role": "owner"},
        {"days": True},
        {"days": 60},
        {"preferences": {"style": "elevated"}},
        {"preferences": {"secret": "text"}},
        {"preferences": {"favorites": ["gpu", "gpu"]}},
        {"preferences": {"favorites": ["unknown"]}},
        {"preferences": {"favorites": ["gpu", "cpu", "network", "usage"]}},
        {"preferences": {"paused": "false"}},
    ],
)
def test_memory_is_bounded_and_structured(payload):
    with pytest.raises(ValidationError):
        SaveMemory.model_validate({"preferences": {}, **payload})


@pytest.mark.parametrize(
    "extra",
    ["messages", "url", "tool", "actions", "credentials", "user_id", "role", "scope"],
)
def test_skill_requests_never_accept_user_data_or_grants(extra):
    with pytest.raises(ValidationError):
        RunInspection(kind="gpu", **{extra: "unexpected"})


@pytest.mark.asyncio
async def test_member_cannot_run_or_pin_a_management_skill():
    ctx = _ctx()
    owner = Assistant(_request(ctx), ctx)
    for kind in (
        "gpu",
        "deployments",
        "team_usage",
        "health",
        "alerts",
        "files",
        "routes",
    ):
        with pytest.raises(ForbiddenException):
            await run_check(owner, kind, "zh", None)
        with pytest.raises(ForbiddenException):
            await aw.change_memory(
                aw.workspace_for(ctx),
                None,
                SaveMemory(days=1, preferences=Preferences(favorites=[kind])),
            )


@pytest.mark.asyncio
async def test_clear_pause_stale_writes_and_expiry(monkeypatch):
    workspace = aw.workspace_for(_ctx())
    session = AsyncMock()
    store = []
    session.add = lambda row: store.append(row) if not store else None
    session.delete.side_effect = store.remove

    @asynccontextmanager
    async def connection():
        yield session

    monkeypatch.setattr(aw, "async_session", connection)
    monkeypatch.setattr(
        aw,
        "_current",
        AsyncMock(side_effect=lambda *a, **kw: store[0] if store else None),
    )
    initial = SaveMemory(
        days=7, preferences=Preferences(style="brief", favorites=["usage"])
    )
    saved = await aw.change_memory(workspace, None, initial)
    assert (
        saved.revision
        and await aw.active_preferences(workspace, saved.revision)
        == initial.preferences
    )
    assert store[0].user_id == 1 and store[0].space_id == 10
    assert not await aw.active_preferences(workspace, uuid4())
    with pytest.raises(ConflictException):
        await aw.change_memory(workspace, None, initial)
    paused = await aw.change_memory(
        workspace,
        saved.revision,
        SaveMemory(revision=saved.revision, preferences=Preferences(paused=True)),
    )
    assert not await aw.active_preferences(workspace, paused.revision)
    assert paused.expires_at == saved.expires_at
    await aw.change_memory(workspace, paused.revision, None)
    assert not (await aw.read_memory(workspace)).preferences
    with pytest.raises(ConflictException):
        await aw.change_memory(workspace, paused.revision, initial)
    await aw.change_memory(workspace, None, initial)
    store[0].expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert not await aw.active_preferences(workspace, UUID(store[0].revision))


@pytest.mark.asyncio
async def test_preferences_never_reach_external_models_or_private_turns(monkeypatch):
    ctx = _ctx()
    memory = AsyncMock(return_value=Preferences(style="steps", language="en"))
    monkeypatch.setattr(aw, "active_preferences", memory)
    for args in (
        {"temporary": True},
        {"restrict_tools": True},
        {"selection": {"source": "provider", "provider_id": 7, "model": "remote"}},
    ):
        chat = _chat(
            ctx,
            memory_revision=uuid4(),
            context={"resource": "worker", "resource_id": 99},
            **args,
        )
        await aw.prepare_turn(_request(ctx), ctx, chat)
        assert not aw.answer_instruction(chat)
        if chat.temporary:
            assert chat.conversation_id is None
            assert chat.context is None
    memory.assert_not_awaited()
    saved = _chat(ctx, memory_revision=uuid4())
    await aw.prepare_turn(_request(ctx), ctx, saved)
    assert "English" in aw.answer_instruction(saved)
    assert "numbered" in aw.answer_instruction(saved)


@pytest.mark.parametrize(
    "text,skill",
    [
        ("自分の権限を教えてください。", "access"),
        ("GPU の空き容量は？", "gpu"),
        ("モデルルートの状態", "routes"),
        ("先月の私の使用量", None),
        ("GPUの空き容量を増やす方法", None),
        ("キャッシュサービスの状態を確認して再起動", None),
        ("我有哪些权限？", "access"),
        ("我能调用哪些模型？", "available_models"),
        ("查一下我的用量", "usage"),
        ("我的多媒体用量", "media"),
        ("本月账单", "billing"),
        ("集群状态", "clusters"),
        ("我的部署概览", "deployments"),
        ("模型路由是否就绪", "routes"),
        ("模型文件下载进度", "files"),
        ("缓存服务是否健康", "cache"),
        ("压测任务进度", "benchmarks"),
        ("团队用量", "team_usage"),
        ("数据库状态", "health"),
        ("帮我删除模型文件", None),
        ("上一周的我的用量", None),
        ("请写一个数据库状态示例", None),
        ("帮我重启缓存服务", None),
        ("今天我的用量", None),
        ("本月账单历史", None),
    ],
)
def test_new_read_only_intents(text, skill):
    assert direct_check(text) == skill


@pytest.mark.asyncio
async def test_server_owned_queries_project_values_and_ignore_raw_fields():
    app = FastAPI()
    seen = []

    @app.get("/v2/{name:path}")
    async def read(name: str, request: Request):
        assert request.headers["x-organization-id"] == "10"
        seen.append(name)
        row = {
            "name": "service-A",
            "private": "confidential",
            "state_message": "never output",
        }
        if name == "models":
            rows = [
                {**row, "replicas": 2, "ready_replicas": 1},
                {**row, "replicas": 0, "ready_replicas": 0},
            ]
            return {"pagination": {"total": 104}, "items": rows}
        if name == "model-routes":
            return {
                "pagination": {"total": 1},
                "items": [{**row, "targets": 2, "ready_targets": 1}],
            }
        return {"pagination": {"total": 0}, "items": []}

    @app.post("/v2/usage/breakdown")
    async def usage(request: Request):
        body = await request.json()
        seen.append(body["scope"])
        assert body["group_by"] == ["date"] and not body.get("filters")
        return {
            "summary": {
                "input_tokens": 100,
                "input_cached_tokens": 80,
                "output_tokens": 25,
                "total_tokens": 125,
                "api_requests": 9,
            }
        }

    ctx = _ctx(role=OrgRole.OWNER)
    for kind, expected in (
        ("deployments", "未完全就绪 1 项"),
        ("routes", "目标就绪"),
        ("usage", "80.0%"),
        ("team_usage", "125"),
    ):
        owner = Assistant(_request(ctx, app), ctx)
        answer = await run_check(owner, kind, "zh", None)
        assert not answer.actions and answer.sources and expected in answer.message
        assert (
            "confidential" not in answer.message
            and "never output" not in answer.message
        )
        if kind == "deployments":
            assert "2/104" in answer.message and "已缩至零副本 1" in answer.message
    assert seen == ["models", "model-routes", "self", "all"]


@pytest.mark.asyncio
async def test_japanese_skill_pref_is_scoped_and_overrides_the_locale():
    ctx = _ctx()
    owner = Assistant(_request(ctx, FastAPI()), ctx)
    pref = Preferences(language="ja")
    chat = _chat(ctx)
    chat._answer_language = pref.language
    assert "Japanese" in aw.answer_instruction(chat)
    answer = await run_check(owner, "access", "en-US", pref)
    assert "組織メンバー" in answer.message and not answer.actions
    assert "組織メンバー" in (await run_check(owner, "access", "ja-JP", None)).message
    with pytest.raises(ForbiddenException):
        await run_check(owner, "overview", "ja-JP", pref)
    with pytest.raises(ValidationError):
        Preferences(language="es")


def test_inventory_japanese_only_handles_unfiltered_counts():
    data = {"gpus": {"total": 2, "items": [{"name": "A"}, {"name": "B"}]}}
    assert _inventory_query("GPUは何枚ありますか？")
    assert _inventory_query("GPU の一覧を教えてください")
    assert not _inventory_query("利用可能な GPU は何枚ありますか？")
    assert "2 枚" in _gpu_inventory("GPUの一覧", data, ())
    assert "2 枚" in _gpu_inventory("List GPUs", data, (), "ja")
    assert _gpu_inventory("GPUの枚数だけ", data, ()) == "2"
    assert _gpu_inventory("GPUの一覧", data, (), "en").startswith("Visible GPUs: 2")
    assert "取得できません" in _gpu_inventory("GPUの一覧", {}, ())


@pytest.mark.asyncio
async def test_korean_answer_preference_and_skill_authorization_are_independent():
    ctx = _ctx()
    owner = Assistant(_request(ctx, FastAPI()), ctx)
    pref = Preferences(language="ko")
    chat = _chat(ctx)
    chat._answer_language = pref.language
    assert "Korean" in aw.answer_instruction(chat)
    answer = await run_check(owner, "access", "ja-JP", pref)
    assert "조직 구성원" in answer.message and not answer.actions
    assert "조직 구성원" in (await run_check(owner, "access", "ko-KR", None)).message
    with pytest.raises(ForbiddenException):
        await run_check(owner, "overview", "ko-KR", pref)


@pytest.mark.parametrize(
    "text, kind",
    [
        ("내 권한을 알려 주세요.", "access"),
        ("모델 라우트 상태", "routes"),
        ("이번 달 요금", "billing"),
        ("지금 모델을 삭제해 주세요", None),
        ("지난주 GPU 여유 메모리", None),
        ("내 권한을 알려 주세요. 배포를 변경해 주세요.", None),
        (
            "GPU メモリの空き容量が最も多いのはどの GPU ですか？物理的な空き容量とスケジューラーが割り当て可能な容量を区別してください。",
            "gpu",
        ),
        ("현재 리소스 경보를 조회하고 조치 방법을 알려 주세요.", "alerts"),
        (
            "여유 메모리가 가장 많은 GPU는 무엇인가요? 물리적 여유 메모리와 스케줄러가 할당할 수 있는 메모리를 구분해 주세요.",
            "gpu",
        ),
        ("ストレージの使用量、空き容量、アラートを確認してください。", "storage"),
        ("先週のストレージの使用量、空き容量、アラートを確認してください。", None),
    ],
)
def test_localized_shortcuts_require_exact_read_only_prompts(text, kind):
    assert direct_check(text) == kind


def test_inventory_korean_is_limited_to_unfiltered_authorized_totals():
    data = {"gpus": {"total": 2, "items": [{"name": "A"}, {"name": "B"}]}}
    assert _inventory_query("GPU가 몇 개 있나요?")
    assert _inventory_query("GPU 목록을 보여 주세요.")
    assert not _inventory_query("사용 가능한 GPU가 몇 개 있나요?")
    assert not _inventory_query("GPU 3번의 메모리 목록을 보여 주세요")
    assert "2개" in _gpu_inventory("GPU 목록", data, ())
    assert "2개" in _gpu_inventory("List GPUs", data, (), "ko")
    assert _gpu_inventory("GPU 개수만", data, ()) == "2"
    assert _gpu_inventory("GPU 목록", data, (), "en").startswith("Visible GPUs: 2")
    assert "가져올 수 없습니다" in _gpu_inventory("GPU 목록", {}, ())


@pytest.mark.parametrize(
    "locale,display",
    [("zh", "112.00元"), ("en", "USD 15.00"), ("ja", "2,240円"), ("ko", "22,400원")],
)
def test_billing_skill_uses_the_posted_total_even_with_multiple_rate_versions(
    locale, display
):
    from tokenflash.server.assistant_skills import _billing

    out = Findings(locale == "zh", (), ja=locale == "ja", ko=locale == "ko")
    _billing(
        out,
        {
            "line_item_count": 2,
            "by_currency": {"CNY": "112.00"},
            "fx_snapshot": {
                "amounts": {"CNY": "112", "JPY": "2240", "KRW": "22400", "USD": "15"},
                "versions": [2, 3],
                "without_fx": 0,
            },
        },
        SimpleNamespace(role="owner"),
    )
    assert display in out.sections[0]
    assert out.destinations == ["billing"]


def test_billing_skill_does_not_estimate_missing_historical_rates_or_round_small_charges_to_zero():
    from tokenflash.server.assistant_skills import _billing

    out = Findings(False, (), ko=True)
    _billing(
        out,
        {"line_item_count": 2, "by_currency": {"CNY": "0.00000001", "USD": "1.2"}},
        SimpleNamespace(role="owner"),
    )
    assert "CNY 0.00000001" in out.sections[0] and "USD 1.20" in out.sections[0]
    assert "원" not in out.sections[0]
