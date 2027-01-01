"""Read-only operational checks use authenticated API data, never model guesses."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException, Request

from tokenflash.api.exceptions import BadRequestException
from tokenflash.api.tenant import TenantContext
from tokenflash.schemas.principals import PrincipalType, OrgRole
from tokenflash.schemas.assistant import AssistantChatRequest
from tokenflash.server.assistant import Assistant
from tokenflash.server.assistant_inspection import direct_check, requested_check


def _chat(text, **kwargs):
    return AssistantChatRequest(
        selection={"source": "deployment", "model_id": 42, "model": "sample"},
        messages=[{"role": "user", "content": text}],
        **kwargs,
    )


@pytest.mark.parametrize(
    "text, expected",
    [
        ("请查询平台当前有哪些资源告警，给出指标和处理建议。", "alerts"),
        ("哪张 GPU 剩余显存最多？给我准确的卡号、剩余 GiB 和可分配显存。", "gpu"),
        ("哪些 GPU 还有可用显存？", "gpu"),
        ("哪块显卡最空闲", "gpu"),
        ("Which GPU has the most free VRAM?", "gpu"),
        ("帮我做一次平台巡检", "overview"),
        ("当前存储容量怎么样", "storage"),
        ("CPU 使用率", "cpu"),
        ("Show active alerts", "alerts"),
        ("网络有丢包吗？", "network"),
        ("哪些模型实例异常？帮我找出原因。", "instances"),
        ("有哪些 GPU？", None),
        ("当前平台共有几张 GPU？请只回答数量。", None),
        ("GPU 3 剩余显存有多少", None),
        ("哪张 GPU 支持 FP8？", None),
        ("当前可用 GPU 适合什么模型？", None),
        ("帮我写一段查询当前 CPU 使用率的代码", None),
        ("How to check available GPU memory?", None),
        ("Show free GPU memory", "gpu"),
        ("过去一周的告警趋势", None),
        ("帮我清理磁盘空间", None),
        ("创建网络告警规则", None),
        ("如何配置系统巡检？", None),
        ("实例异常请重启", None),
        ("restart failed instances", None),
        ("How do I configure storage alerts?", None),
    ],
)
def test_routing(text, expected):
    assert direct_check(text) == expected


def test_do_not_override_scoped_or_restricted_turns():
    assert requested_check(_chat("巡检", restrict_tools=True)) is None
    assert requested_check(_chat("巡检", mode="deploy")) is None
    assert requested_check(_chat("巡检", context={"resource_id": 7})) is None
    assert requested_check(_chat("巡检", context={"deployment_id": 7})) is None
    assert requested_check(_chat("巡检", context={"excerpt": "log"})) is None
    with pytest.raises(BadRequestException):
        requested_check(_chat("巡检", inspection="overview", restrict_tools=True))


def _page(items, total=None):
    return {
        "items": items,
        "pagination": {"total": len(items) if total is None else total},
    }


def _gpu(index, free, allocatable, **extra):
    gib = 1024**3
    return {
        "worker_id": 4,
        "worker_name": "Node",
        "index": index,
        "name": "A10",
        "memory": {
            "total": 24 * gib,
            "used": (24 - free) * gib,
            "allocatable": allocatable * gib if allocatable is not None else None,
        },
        **extra,
    }


def _metrics(kind, items, alerts):
    return {
        "worker_id": 4,
        "kind": kind,
        "status": "online",
        "thresholds": {kind: 85},
        "threshold_synced": True,
        "items": items,
        "alerts": alerts,
    }


@pytest.fixture
def data():
    return {
        "workers": _page([{"id": 4, "name": "Node", "state": "ready"}]),
        "gpu-devices": _page(
            [
                _gpu(0, 10, 0),
                _gpu(1, 8, 7),
                _gpu(2, 20, 3),
                _gpu(3, 23, 21, maintenance=True),
                _gpu(4, 6, None),
            ]
        ),
        "model-instances": _page(
            [
                {"name": "ok", "state": "running"},
                {"name": "cold", "state": "starting"},
                {
                    "name": "broken",
                    "state": "error",
                    "state_message": "CUDA out of memory password=secret",
                },
                {"name": "[do](x)", "state": "unreachable"},
            ]
        ),
        "storage": _metrics(
            "storage",
            [
                {
                    "key": "/data",
                    "metrics": {"usage": 92.3, "filesystem_avail_bytes": 17 * 1024**3},
                }
            ],
            [{"name": "storage", "state": "firing", "item": "/data"}],
        ),
        "network": _metrics(
            "network",
            [
                {
                    "key": "eth0",
                    "metrics": {"usage": 0.4, "rx_drops": 0.21, "tx_drops": 0},
                }
            ],
            [{"name": "drops", "state": "pending", "item": "eth0"}],
        ),
        "cpu": _metrics("cpu", [{"key": "cpu", "metrics": {"usage": 4}}], []),
    }


async def _answer(data, text, **kwargs):
    app = FastAPI()
    seen = []

    @app.get("/v2/{name:path}")
    async def read(request: Request, name: str):
        assert request.headers.get("x-organization-id") == "3"
        assert request.headers.get("authorization") == "Bearer test-only"
        seen.append(name)
        if name.endswith("/host-metrics"):
            assert name == "workers/4/host-metrics"
            assert request.query_params["window"] == "15m"
            name = request.query_params["kind"]
        if name not in data:
            raise HTTPException(status_code=403, detail="private")
        return data[name]

    request = Request(
        {
            "type": "http",
            "app": app,
            "headers": [
                (b"x-organization-id", b"3"),
                (b"authorization", b"Bearer test-only"),
            ],
        }
    )
    owner = Assistant(
        request,
        TenantContext(
            user=SimpleNamespace(id=4, kind=PrincipalType.USER),
            current_principal_id=3,
            org_role=OrgRole.OWNER,
            is_platform_admin=False,
        ),
    )
    chat = _chat(text, **kwargs)
    emit = AsyncMock()
    reply = await owner.chat(chat.selection, chat.selection.model, chat, emit)
    assert reply.inspection and not reply.actions
    assert reply.inspection.checked_at
    emit.assert_awaited_once_with("text", reply.message)
    return reply, seen


@pytest.mark.asyncio
async def test_gpu_keeps_physical_and_scheduled_values_separate(data):
    reply, seen = await _answer(data, "哪张卡的剩余显存最多？")
    assert "GPU 2" in reply.message
    assert "20.00 GiB" in reply.message and "3.00 GiB" in reply.message
    assert "GPU 1" in reply.message and "7.00 GiB" in reply.message
    assert "GPU 3" not in reply.message and "4/5" in reply.message
    assert "0.00 GiB" in reply.message
    assert set(seen) == {"gpu-devices", "workers"}


@pytest.mark.asyncio
async def test_platform_check_uses_only_visible_rows_and_scrubs_messages(data):
    answer, _ = await _answer(data, "平台巡检")
    assert "1 运行中，1 未就绪，2 异常" in answer.message
    assert "内存不足" in answer.message
    assert "secret" not in answer.message and "](" not in answer.message
    assert "0.21 包/秒" in answer.message and "17.00 GiB" in answer.message
    assert "待确认" in answer.message and "告警中" in answer.message
    assert set(answer.inspection.destinations) == {
        "workers",
        "gpus",
        "deployments",
        "networks",
        "storage",
    }
    assert len(answer.sources) == 6


@pytest.mark.asyncio
async def test_instances_redact_raw_errors_and_distinguish_startup(data):
    reply, seen = await _answer(data, "人工检查", inspection="instances")
    assert seen == ["model-instances"]
    assert "启动中" in reply.message and "secret" not in reply.message
    assert "](" not in reply.message


@pytest.mark.asyncio
async def test_monitoring_failure_not_zero_or_success(data):
    data.pop("network")
    data.pop("cpu")
    data["storage"]["alerts"] = []
    answer, _ = await _answer(data, "查一下当前告警")
    assert "2/3" in answer.message and "采样超阈值" in answer.message
    assert "告警中" not in answer.message and "92.3%" in answer.message
    data.pop("storage")
    reply, _ = await _answer(data, "查一下当前告警")
    assert "无法判断" in reply.message and "private" not in reply.message
    assert "0 项" not in reply.message


@pytest.mark.asyncio
async def test_never_report_offline_samples_as_current(data):
    data["storage"]["status"] = "offline"
    reply, seen = await _answer(data, "当前磁盘使用率")
    assert "无法判断" in reply.message
    assert "92.3%" not in reply.message and "17.00 GiB" not in reply.message
    assert len(seen) == 2


@pytest.mark.asyncio
async def test_denied_inventory_never_queries_hidden_workers(data):
    reply, seen = await _answer({}, "资源告警")
    assert seen == ["workers"] and reply.sources == []
    assert "暂不可用" in reply.message
    assert "private" not in reply.message


@pytest.mark.asyncio
async def test_english_and_incomplete_coverage(data):
    data["workers"]["pagination"]["total"] = 12
    answer, _ = await _answer(data, "Check system health")
    assert "1/12" in answer.message
    assert "RX drops 0.21" in answer.message and "GPU 2" in answer.message
    assert answer.inspection.kind == "overview"
