"""Read narrowly defined summaries with the user's own API client."""

import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

import httpx

from tokenflash.schemas.assistant import AssistantSource, InspectionKind
from tokenflash.server.assistant_findings import _number, _size

_PATHS = {
    "clusters": "/clusters",
    "deployments": "/models",
    "routes": "/model-routes",
    "files": "/model-files",
    "cache": "/cache-services",
    "benchmarks": "/benchmarks",
}
_ASK = (
    (
        "access",
        r"(?:我|小闪|助手)(?:当前|现在)?(?:能做什么|有什[么麼]权限|有哪些权限|是什么角色|可以做什么)|我的权限|what can (?:i|you) do|my permissions",
    ),
    (
        "available_models",
        r"我(?:当前|现在)?(?:可用|能用|可以用|能调用|可以调用|能访问)(?:的|哪些)模型|(?:哪些|多少)模型(?:可以调用|可用)|我的可用模型|models (?:can i use|available to me)",
    ),
    (
        "health",
        r"平台组件健康|数据库(?:和事件总线)?(?:状态|健康|延迟)|事件总线(?:状态|积压)|system component health",
    ),
    (
        "cache",
        r"(?:kv\s*缓存|缓存服务|kv\s*cache).*(?:运行|正常|健康|状态|异常|就绪|health|status)",
    ),
    (
        "files",
        r"(?:模型文件|模型权重)(?:的|下载|占用|有|共|多少|总)*(?:大小|空间|状态|失败|下载|异常|就绪|占用|进度)|model file (?:status|downloads)",
    ),
    (
        "routes",
        r"(?:模型路由|网关路由|路由目标).*(?:就绪|异常|正常|状态|不可用|健康|可用|数量|几条)|route (?:readiness|health)",
    ),
    (
        "clusters",
        r"集群(?:的)?(?:就绪|列表|数量|状态|有几个)|cluster (?:readiness|inventory)",
    ),
    (
        "deployments",
        r"(?:部署|副本)(?:的|有|的模型)?(?:副本数|就绪情况|就绪率|概况|概览|汇总|多少个)|deployment (?:summary|readiness)",
    ),
    (
        "benchmarks",
        r"(?:压测|基准测试)(?:任务)?(?:的)?(?:状态|概况|进度|失败|结果统计)|benchmark (?:status|summary)",
    ),
    (
        "billing",
        r"(?:本月|这个月|当月).{0,8}(?:账单|费用|花了多少|计费金额)|(?:账单|费用).{0,5}(?:本月|这个月)|this month.s (?:bill|cost)",
    ),
    (
        "team_usage",
        r"(?:本组织|全平台|平台|组织|团队)(?:最近|近)?(?:7|七)?天?(?:的)?(?:用量|词元用量|token\s*用量|请求量)|(?:platform|team|org) usage",
    ),
    (
        "media",
        r"(?:我|我的)(?:最近|近)?(?:7|七)?天?(?:的)?(?:图像|音频|语音|视频|多媒体|多模态)(?:生成)?用量|my media usage",
    ),
    (
        "usage",
        r"(?:我|我的)(?:最近|近)?(?:7|七)?天?(?:的)?(?:用量|词元用量|token\s*用量|请求量|用了多少(?:个)?(?:词元|token))|my (?:token )?usage",
    ),
)


def match_skill(text: str) -> Optional[InspectionKind]:
    # Do not answer a different time range or a named subject with a fixed summary.
    if re.search(
        r"今天|今日|本周|上一周|上月|过去|近(?!7|七)\d+天|(?:\d{2,}|[0-689])\s*天|today|yesterday",
        text,
        re.I,
    ):
        return None
    for kind, pattern in _ASK:
        if re.search(pattern, text, re.I):
            return kind
    return None


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError("Incomplete counter")
    return value


def _health(out, result):
    db = result["database"]
    bus = result["event_bus"]
    workers = result["workers"]
    instances = result["model_instances"]
    db_status = (
        out.t("正常", "available") if db["ok"] is True else out.t("异常", "unavailable")
    )
    ready, nodes = _count(workers["ready"]), _count(workers["total"])
    running, models = _count(instances["running"]), _count(instances["total"])
    if ready > nodes or running > models:
        raise ValueError("Inconsistent health counters")
    node_status = (
        out.t(f"节点就绪 {ready}/{nodes}", f"Workers ready {ready}/{nodes}")
        if nodes
        else out.t("暂无节点", "No workers")
    )
    instance_status = (
        out.t(f"实例运行 {running}/{models}", f"instances running {running}/{models}")
        if models
        else out.t("暂无实例", "no instances")
    )
    depth, full = _count(bus["queue_depth"]), _count(bus["full_queues"])
    out.section(
        out.t(
            f"平台组件 · 数据库{db_status}",
            f"Platform components · database {db_status}",
        ),
        f"{node_status} · {instance_status}",
        out.t(
            f"事件总线积压 {depth} 条 · 满队列 {full} 个。",
            f"Event bus backlog {depth} · full queues {full}.",
        ),
    )
    out.destinations.extend(["workers", "deployments"])


def _access(out, workspace):
    role = {
        "admin": out.t("平台管理员", "Platform administrator"),
        "owner": out.t("组织所有者", "Organization owner"),
        "member": out.t("组织成员", "Organization member"),
        "personal": out.t("个人用户", "Personal user"),
    }[workspace.role]
    scope = {
        "personal": out.t("个人空间", "Personal workspace"),
        "platform": out.t("全平台", "Entire platform"),
        "organization": out.t("当前组织", "Current organization"),
    }[workspace.space]
    count = len(workspace.skills)
    out.section(
        out.t(f"{role} · {scope}", f"{role} · {scope}"),
        out.t(
            f"可用 {count} 项只读技能。当前角色只能访问授权范围内的数据。",
            f"{count} read-only skills. All queries are limited to your authorized scope.",
        ),
        (
            out.t(
                "变更须逐项确认，提交时会重新核对身份和权限。",
                "Changes require individual confirmation and a fresh permission check.",
            )
            if workspace.can_propose
            else out.t(
                "当前身份不能通过小闪变更部署或发起压测。",
                "This role cannot change deployments or start benchmarks through the assistant.",
            )
        ),
        out.t(
            "偏好归个人所有，同一组织的其他成员也不能读取。",
            "Your preferences are private, including within this organization.",
        ),
    )


async def _models(owner, api, out):
    result = await api.get("/v1/models")
    result.raise_for_status()
    models = result.json()["data"]
    if not isinstance(models, list):
        raise ValueError("No model list")
    names = sorted(set(item["id"] for item in models))
    count = len(names)
    owner.sources["/v1/models"] = AssistantSource(
        name="/v1/models", summary=f"{count} visible"
    )
    out.section(
        out.t(f"我能调用的模型 · {count} 个", f"Models available to me · {count}"),
        " · ".join(out.label(name) for name in names[:10]),
        out.t("仅列出前 10 个。", "Showing the first 10.") if count > 10 else "",
        out.t(
            "这是当前账号可见的推理路由，实际调用还受配额和模型状态限制。",
            "These routes are visible to your account. Availability depends on quota and model state.",
        ),
    )


async def _usage(owner, api, kind, out, workspace):
    # The breakdown endpoint is an aggregate-only POST. Never select individuals,
    # request bodies, prompt contents or key identifiers.
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=6)
    team = kind == "team_usage"
    result = await api.post(
        "/v2/usage/breakdown",
        json={
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "scope": "all" if team else "self",
            "group_by": ["date"],
            "page": 1,
            "perPage": 7,
        },
    )
    result.raise_for_status()
    data = result.json()["summary"]
    label = out.t("我的用量", "My usage")
    if team:
        label = (
            out.t("平台用量", "Platform usage")
            if workspace.space == "platform"
            else out.t("组织用量", "Organization usage")
        )
    period = f"{start:%Y-%m-%d} – {end:%Y-%m-%d} · UTC"
    if kind == "media":
        images = _count(data["image_count"])
        videos = _count(data["video_count"])
        chars = _count(data["audio_characters"])
        seconds = data["audio_seconds"]
        unknown = _count(data["audio_unknown_duration_requests"])
        if not _number(seconds):
            raise ValueError("No audio duration")
        out.section(
            out.t("我的多媒体用量 · 近 7 天", "My media usage · last 7 days"),
            out.t(
                f"图片 {images:,} 张 · 视频 {videos:,} 个 · 音频 {seconds:,.1f} 秒 · 合成 {chars:,} 字符",
                f"Images {images:,} · videos {videos:,} · audio {seconds:,.1f} s · speech {chars:,} characters",
            ),
            (
                out.t(
                    f"另有 {unknown:,} 次音频请求未记录时长。",
                    f"{unknown:,} audio requests have no recorded duration.",
                )
                if unknown
                else ""
            ),
            period,
        )
    else:
        tokens = _count(data["total_tokens"])
        requests = _count(data["api_requests"])
        cached = _count(data["input_cached_tokens"])
        incoming = _count(data["input_tokens"])
        outgoing = _count(data["output_tokens"])
        rate = f"{cached / incoming:.1%}" if incoming and cached <= incoming else "—"
        out.section(
            out.t(
                f"{label} · 近 7 天 {tokens:,} 词元",
                f"{label} · {tokens:,} tokens in 7 days",
            ),
            out.t(
                f"{requests:,} 次请求 · 输入 {incoming:,} · 输出 {outgoing:,}",
                f"{requests:,} requests · input {incoming:,} · output {outgoing:,}",
            ),
            out.t(
                f"缓存输入 {cached:,} · 占输入 {rate}",
                f"Cached input {cached:,} · {rate} of input",
            ),
            period,
        )
    owner.sources["/usage/breakdown"] = AssistantSource(
        name="/v2/usage/breakdown", summary=period
    )
    out.destinations.append("usage")


def _billing(out, data, workspace):
    count = _count(data["line_item_count"])
    amounts = []
    for currency, amount in sorted(data["by_currency"].items()):
        value = Decimal(str(amount))
        if not value.is_finite() or abs(value.adjusted()) > 24:
            raise ValueError("Bad billing amount")
        amounts.append(f"{out.label(currency)} {value:,.6f}".rstrip("0").rstrip("."))
    title = {
        "owner": out.t("组织", "Organization"),
        "admin": out.t("平台", "Platform"),
    }.get(workspace.role, out.t("个人", "Personal"))
    out.section(
        out.t(
            f"本月{title}账单 · {count} 条明细",
            f"{title} bill this month · {count} line items",
        ),
        " · ".join(amounts[:8]) or out.t("还没有计费明细。", "No billing entries yet."),
        out.t(
            "按币种分别汇总，未入账的用量不计入本次结果。",
            "Totals by currency. Unposted usage is excluded.",
        ),
    )
    out.destinations.append("billing")


def _replica_readiness(row):
    """Return desired, covered and extra ready replicas, without masking a missing role."""
    desired, ready = _count(row["replicas"]), _count(row["ready_replicas"])
    roles = row.get("roles")
    # With split serving, replicas is an on/off switch. Each role has
    # its own target and a surplus router cannot make up for a missing decoder.
    if desired and roles:
        status = row.get("role_status") or {}
        desired = sum(_count(role["replicas"]) for role in roles)
        if status:
            covered = sum(
                min(_count(role["replicas"]), _count(status[role["name"]]["ready"]))
                for role in roles
            )
            if covered > ready:
                raise ValueError("Inconsistent role readiness")
            return desired, covered, ready - covered
    return desired, min(desired, ready), max(0, ready - desired)


def _readiness(out, kind, rows):
    targets = {
        "clusters": ("workers", "ready_workers"),
        "deployments": ("replicas", "ready_replicas"),
        "routes": ("targets", "ready_targets"),
    }
    total_key, ready_key = targets[kind]
    label, unit = {
        "clusters": (out.t("集群", "Clusters"), out.t("节点", "workers")),
        "deployments": (out.t("模型部署", "Deployments"), out.t("副本", "replicas")),
        "routes": (out.t("模型路由", "Model routes"), out.t("目标", "targets")),
    }[kind]
    if not rows:
        out.section(
            label,
            out.t("当前范围内暂无可见记录。", "No visible entries in this workspace."),
        )
        return
    issues = []
    zero = ready = total = extra = 0
    for row in rows:
        if kind == "deployments":
            expected, observed, surplus = _replica_readiness(row)
            extra += surplus
        else:
            expected = _count(row[total_key])
            observed = _count(row[ready_key])
        ready += observed
        total += expected
        if expected == 0:
            zero += 1
        elif observed < expected:
            issues.append(f"{out.label(row['name'])} {observed}/{expected}")
    idle = (
        out.t("已缩至零副本", "scaled to zero")
        if kind == "deployments"
        else out.t(f"未配置{unit}", f"without {unit}")
    )
    out.section(
        (
            out.t(
                f"{label} · {ready}/{total} 个{unit}就绪",
                f"{label} · {ready}/{total} {unit} ready",
            )
            if total
            else out.t(
                (
                    f"{label} · {idle}"
                    if kind != "deployments"
                    else "模型部署 · 均已缩至零副本"
                ),
                f"{label} · {idle}",
            )
        ),
        out.t(
            f"检查 {len(rows)} 项 · 未完全就绪 {len(issues)} 项 · {idle} {zero} 项",
            f"Checked {len(rows)} · not fully ready {len(issues)} · {idle} {zero}",
        ),
        " · ".join(issues[:4]),
        (
            out.t(
                f"另有 {extra} 个已就绪副本超出对应角色的目标数，未计入就绪比例。",
                f"{extra} ready replicas above their targets are excluded from this ratio.",
            )
            if extra
            else ""
        ),
        (
            out.t(
                "先查看未就绪项的目标状态和实例事件。",
                "Review the affected targets and instance events.",
            )
            if issues
            else ""
        ),
    )


def _statuses(out, kind, rows):
    if not rows and kind in ("files", "cache"):
        label = (
            out.t("模型文件", "Model files")
            if kind == "files"
            else out.t("缓存服务", "Cache services")
        )
        out.section(
            label,
            out.t("当前范围内暂无可见记录。", "No visible entries in this workspace."),
        )
        return
    states = Counter(row["state"] for row in rows)
    if kind == "files":
        sizes = [row.get("size") for row in rows if _number(row.get("size"))]
        out.section(
            out.t(
                f"模型文件 · {states['ready']}/{len(rows)} 就绪",
                f"Model files · {states['ready']}/{len(rows)} ready",
            ),
            out.t(
                f"下载中 {states['downloading']} · 失败 {states['error']}",
                f"Downloading {states['downloading']} · failed {states['error']}",
            ),
            (
                out.t(
                    f"已记录大小合计 {_size(sum(sizes))}，覆盖 {len(sizes)} 项。未扣除重复文件，不能当作可释放空间。",
                    f"Recorded size {_size(sum(sizes))} across {len(sizes)} entries. Shared files may overlap. This is not reclaimable space.",
                )
                if sizes
                else ""
            ),
        )
    elif kind == "cache":
        good = sum(row.get("healthy") is True for row in rows)
        bad = [out.label(row["name"]) for row in rows if row.get("healthy") is False]
        unknown = len(rows) - good - len(bad)
        out.section(
            out.t(
                f"缓存服务 · {good}/{len(rows)} 健康",
                f"Cache services · {good}/{len(rows)} healthy",
            ),
            out.t(
                f"异常 {len(bad)} · 状态未知 {unknown}",
                f"Unhealthy {len(bad)} · unknown {unknown}",
            ),
            " · ".join(bad[:4]),
        )
    else:
        out.section(
            out.t(f"压测任务 · 共 {len(rows)} 项", f"Benchmarks · {len(rows)} jobs"),
            out.t(
                f"已完成 {states['completed']} · 运行中 {states['running']} · 失败 {states['error']}",
                f"Completed {states['completed']} · running {states['running']} · failed {states['error']}",
            ),
            (
                out.t(
                    "可在压测页面设置模型、并发和输入长度，确认后再发起任务。",
                    "Choose a model, concurrency and input length on the benchmark page before confirming a run.",
                )
                if not rows
                else ""
            ),
        )


async def summarize(owner, api, kind, out, workspace):
    """Dispatch through constant endpoints. Never interpret client paths or tool arguments."""
    try:
        if kind == "access":
            _access(out, workspace)
        elif kind == "available_models":
            await _models(owner, api, out)
        elif kind in ("usage", "media", "team_usage"):
            await _usage(owner, api, kind, out, workspace)
        elif kind == "health":
            _health(out, await owner._read(api, "/system/health"))
        elif kind == "billing":
            _billing(out, await owner._read(api, "/billing/summary"), workspace)
        else:
            page = await owner._pages(api, _PATHS[kind], 100)
            rows = page["items"]
            if kind in ("clusters", "deployments", "routes"):
                _readiness(out, kind, rows)
            else:
                _statuses(out, kind, rows)
            if coverage := out.coverage(page):
                out.sections.append(coverage)
            out.destinations.append(kind)
    except (
        httpx.HTTPError,
        TimeoutError,
        TypeError,
        AttributeError,
        ValueError,
        KeyError,
        InvalidOperation,
    ):
        out.unavailable(out.t("当前技能的", "Skill"))
