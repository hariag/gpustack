"""Read-only, tenant-scoped checks for questions which require exact platform data."""

import asyncio
import re
from datetime import datetime, timezone
from typing import Optional

import httpx

from tokenflash.api.exceptions import BadRequestException
from tokenflash.schemas.assistant_workspace import Preferences
from tokenflash.server import assistant_skills, assistant_workspace
from tokenflash.schemas.assistant import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantInspection,
    AssistantSource,
    InspectionKind,
)
from tokenflash.server.assistant_findings import (
    Findings,
    describe_alerts,
    describe_devices,
    describe_instances,
    describe_workers,
)

# Only direct operational questions should skip the generative model. In particular,
# do not reinterpret how-to questions, logs, attachments, or mutation requests.
_EXCLUDE = re.compile(
    r"教程|概念|假设|假如|如果|昨天|上周|过去|历史|趋势|预估|预计|明天|解释一下|是什么|"
    r"推荐|适合|支持哪些|写一|检查脚本|示例|代码|命令|含义|原理|怎么用|"
    r"如何(?:配置|创建|设置|接入|部署|调整|修改)|怎么(?:配置|创建|设置|接入|部署|调整|修改)|"
    r"删除|重启|扩容|清空|清理|修改|配置|设置|创建|禁用|启用|调[整高低]|回滚|更新|"
    r"帮我部署|需要几张|多少张|几张卡|告警规则|告警阈值|告警通知|[<>{}\n]|"
    r"\b(?:would|if|yesterday|history|historical|reset|restart|delete|deploy|configure|"
    r"enable|disable|set|create|explain|write|rules?|thresholds?|examples?|scripts?|forecast|"
    r"how (?:to|do|can)|implement|code|tutorial|recommend|compare)\b",
    re.I,
)
_NAMED_RESOURCE = re.compile(
    r"(?:GPU|显卡|节点|主机|集群|worker|cluster)\s*[#:]?\s*\d+|"
    r"\d+\s*号(?:显卡|卡)|(?:节点|集群|主机|模型|实例)\s*[a-z0-9][\w.-]+|"
    r"\b(?:node|worker|cluster|model|instance)\s+(?:[\w.-]*\d|named)\b|"
    r"\b(?:[a-z0-9]+[-_:./]){2,}[a-z0-9]+|@|/\w+",
    re.I,
)
_HEALTH = re.compile(
    r"巡检|体检|健康检查|健康状况|运行状况|系统状态|平台状态|平台健康|系统健康|"
    r"(?:平台|集群|系统).{0,6}(?:正常吗|有(?:没有|什么|哪些)?问题|异常)|"
    r"\b(?:health check|check(?: the)? (?:platform|system|cluster)|"
    r"(?:platform|cluster|system) (?:health|status))\b",
    re.I,
)
_GPU = re.compile(
    r"(?:显存|GPU|显卡).{0,18}(?:可用|空闲|剩余|还剩|余量|最多|最空|空余|可分配|空着|空的)|"
    r"(?:最空|空闲|剩余|可分配|可用|还剩|空余).{0,10}(?:显存|GPU|显卡)|"
    r"(?:free|available|allocatable|remaining|unused).{0,20}(?:vram|gpu)|"
    r"(?:gpu|vram).{0,25}(?:available|free|remaining|allocatable|unused)",
    re.I,
)
_INSTANCE = re.compile(
    r"(?:模型|实例|部署).{0,14}(?:报错|异常|故障|失败|不可用|没跑|没起来|没启动|未就绪|运行状态|运行中|有问题)|"
    r"(?:失败|异常|运行中|故障|不可用).{0,8}(?:模型|实例|部署)|"
    r"(?:failed|unhealthy|failing|running|unavailable).{0,12}(?:models|deployments|instances)|"
    r"(?:models|deployments|instances).{0,12}(?:failed|failing|unhealthy|running|down)",
    re.I,
)
_HOST = {
    "network": re.compile(
        r"网络|网卡|丢包|吞吐量|network|packet loss|packet drops?", re.I
    ),
    "storage": re.compile(r"磁盘|硬盘|存储|挂载点|disk|storage|filesystem", re.I),
    "cpu": re.compile(r"CPU|处理器|主机负载|系统负载", re.I),
}
_HOST_SIGNAL = re.compile(
    r"告警|异常|丢包|使用率|容量|满了|空间|用量|状况|压力|负载|占用|报警|状态|"
    r"\b(?:usage|alerts?|high|full|free|status|packet (?:loss|drops?))\b",
    re.I,
)
_ALERTS = re.compile(
    r"(?:目前|当前|现在|最近|查看|看看|查询|查下|查一下|列出|平台|资源|系统|正在|哪些|什么|有|活跃|还在|处理).{0,12}(?:告警|报警|预警)|"
    r"^(?:资源)?(?:告警|报警|预警)(?:有哪些|情况|列表|了吗|吗|怎么处理)?[?？。!！]*$|"
    r"\b(?:any|active|current|resource|show|list|check|firing|platform|what|which).{0,18}alerts?\b",
    re.I,
)


def direct_check(text: str) -> Optional[InspectionKind]:
    text = text.strip()
    if (
        not text
        or len(text) > 160
        or _EXCLUDE.search(text)
        or _NAMED_RESOURCE.search(text)
    ):
        return None
    if skill := assistant_skills.match_skill(text):
        return skill
    if _INSTANCE.search(text):
        return "instances"
    if _GPU.search(text):
        return "gpu"
    if _HOST_SIGNAL.search(text):
        kinds = [key for key, pattern in _HOST.items() if pattern.search(text)]
        if len(kinds) == 1:
            return kinds[0]
        if kinds:
            return "overview"
    if _ALERTS.search(text):
        return "alerts"
    if _HEALTH.search(text):
        return "overview"
    return None


def requested_check(chat: AssistantChatRequest) -> Optional[InspectionKind]:
    last = chat.messages[-1]
    if (
        chat.restrict_tools
        or chat.mentions
        or last.role != "user"
        or last.images
        or last.evidence
        or chat.mode not in (None, "auto")
    ):
        if chat.inspection:
            raise BadRequestException(message="This turn cannot run a platform check.")
        return None
    if chat.inspection:
        return chat.inspection
    if chat.context and (
        chat.context.excerpt
        or chat.context.resource_id
        or chat.context.model_id
        or chat.context.deployment_id
    ):
        return None
    return direct_check(last.content)


# Bound reads within a chat turn even if thousands of workers are visible.
_MAX_HOSTS = 8
_KINDS = ("storage", "network", "cpu")
_READ_ERRORS = (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError)


async def _inventory(owner, api, path):
    try:
        async with asyncio.timeout(6):
            return await owner._pages(api, path, 100)
    except _READ_ERRORS:
        return None


async def _monitors(owner, api, workers, kinds):
    gate = asyncio.Semaphore(3)

    async def one(worker, kind):
        worker_id = worker["id"]
        if type(worker_id) is not int or worker_id <= 0:
            return worker, kind, None
        path = f"/workers/{worker_id}/host-metrics"
        try:
            async with gate, asyncio.timeout(5):
                data = await owner._read(
                    api, path, params={"kind": kind, "window": "15m"}
                )
            if data.get("worker_id") == worker_id and data.get("kind") == kind:
                # The shared reader normally keys by path. Preserve all three
                # independent host snapshots, including their query parameters.
                owner.sources.pop(path, None)
                key = f"{path}?kind={kind}&window=15m"
                owner.sources[key] = AssistantSource(
                    name="/v2" + key, summary=f"{len(data['items'])} · {data['status']}"
                )
                return worker, kind, data
        except _READ_ERRORS:
            pass
        return worker, kind, None

    checks = [(w, k) for w in workers[:_MAX_HOSTS] for k in kinds]
    if not checks:
        return []
    tasks = [asyncio.create_task(one(*item)) for item in checks]
    try:
        finished, _ = await asyncio.wait(tasks, timeout=10)
        return [
            task.result() if task in finished else (*item, None)
            for task, item in zip(tasks, checks)
        ]
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def inspect_platform(owner, chat, kind: InspectionKind, emit):
    """Read through the normal API with the caller's credentials and organization."""
    zh = (chat.locale or "").lower().startswith("zh") or bool(
        re.search(r"[\u4e00-\u9fff]", chat.messages[-1].content)
        and not (chat.locale or "").lower().startswith("ja")
    )
    return await run_check(
        owner,
        kind,
        "zh" if zh else "en",
        Preferences(style=chat._answer_style, language=chat._answer_language),
        emit,
    )


async def run_check(
    owner, kind: InspectionKind, locale: str, pref: Optional[Preferences], emit=None
):
    workspace = assistant_workspace.workspace_for(owner.ctx)
    assistant_workspace.check_skill(workspace, kind)
    zh = (
        (pref.language if pref and pref.language != "auto" else locale)
        .lower()
        .startswith("zh")
    )
    out = Findings(zh, owner._secrets({}))
    async with owner._platform_api() as api:
        if kind in ("overview", "alerts", "gpu", "instances", *_KINDS):
            await _infra(owner, api, kind, out)
        else:
            try:
                async with asyncio.timeout(8):
                    await assistant_skills.summarize(owner, api, kind, out, workspace)
            except TimeoutError:
                out.unavailable(out.t("当前技能的", "Skill"))
    message = _present(out, pref)
    if emit:
        await emit("text", message)
    return AssistantChatResponse(
        message=message,
        actions=[],
        sources=[owner.sources[k] for k in sorted(owner.sources)],
        inspection=AssistantInspection(
            kind=kind,
            checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            destinations=list(dict.fromkeys(out.destinations)),
        ),
    )


def _present(out, pref):
    if pref and pref.style == "steps":
        parts = out.sections
        heading = ""
        if len(parts) == 1:
            title, *parts = parts[0].split("\n\n")
            if len(parts) < 2:
                return out.message()
            heading = f"{title}\n\n"
        return heading + "\n\n".join(f"{i}. {text}" for i, text in enumerate(parts, 1))
    if pref and pref.style == "brief":
        # Keep every warning, time range and coverage caveat in the short layout.
        return "\n\n".join(section.replace("\n\n", "  \n") for section in out.sections)
    return out.message()


async def _infra(owner, api, kind, out):
    paths = []
    if kind != "instances":
        paths.append("/workers")
    if kind in ("overview", "gpu"):
        paths.append("/gpu-devices")
    if kind in ("overview", "instances"):
        paths.append("/model-instances")
    data = dict(
        zip(paths, await asyncio.gather(*(_inventory(owner, api, p) for p in paths)))
    )
    workers = data.get("/workers")
    if kind == "overview":
        describe_workers(out, workers)
    if kind in ("overview", "alerts", *_KINDS):
        kinds = [kind] if kind in _KINDS else _KINDS
        readings = await _monitors(
            owner, api, (workers or {}).get("items") or [], kinds
        )
        describe_alerts(out, workers, readings, kind, _MAX_HOSTS)
    if "/model-instances" in data:
        describe_instances(out, data["/model-instances"], short=kind == "overview")
    if "/gpu-devices" in data:
        describe_devices(out, data["/gpu-devices"], workers, short=kind == "overview")
