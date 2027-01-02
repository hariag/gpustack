"""Read narrowly defined summaries with the user's own API client."""

import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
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
        out.t("正常", "available", "利用可能", "사용 가능")
        if db["ok"] is True
        else out.t("异常", "unavailable", "利用不可", "사용 불가")
    )
    ready, nodes = _count(workers["ready"]), _count(workers["total"])
    running, models = _count(instances["running"]), _count(instances["total"])
    if ready > nodes or running > models:
        raise ValueError("Inconsistent health counters")
    node_status = (
        out.t(
            f"节点就绪 {ready}/{nodes}",
            f"Workers ready {ready}/{nodes}",
            f"ワーカーノードの準備完了 {ready}/{nodes} 台",
            f"워커 노드 {ready}/{nodes}대 준비 완료",
        )
        if nodes
        else out.t("暂无节点", "No workers", "ワーカーノードなし", "워커 노드 없음")
    )
    instance_status = (
        out.t(
            f"实例运行 {running}/{models}",
            f"instances running {running}/{models}",
            f"インスタンスの稼働数 {running}/{models} 件",
            f"인스턴스 {running}/{models}개 실행 중",
        )
        if models
        else out.t("暂无实例", "no instances", "インスタンスなし", "인스턴스 없음")
    )
    depth, full = _count(bus["queue_depth"]), _count(bus["full_queues"])
    out.section(
        out.t(
            f"平台组件 · 数据库{db_status}",
            f"Platform components · database {db_status}",
            f"プラットフォーム構成 · データベースは{db_status}",
            f"플랫폼 구성 · 데이터베이스 {db_status}",
        ),
        f"{node_status} · {instance_status}",
        out.t(
            f"事件总线积压 {depth} 条 · 满队列 {full} 个。",
            f"Event bus backlog {depth} · full queues {full}.",
            f"イベントバスの未処理件数 {depth} 件 · 満杯のキュー {full} 件。",
            f"이벤트 버스 미처리 항목 {depth}건 · 가득 찬 큐 {full}개",
        ),
    )
    out.destinations.extend(["workers", "deployments"])


def _access(out, workspace):
    role = {
        "admin": out.t(
            "平台管理员",
            "Platform administrator",
            "プラットフォーム管理者",
            "플랫폼 관리자",
        ),
        "owner": out.t(
            "组织所有者", "Organization owner", "組織オーナー", "조직 소유자"
        ),
        "member": out.t(
            "组织成员", "Organization member", "組織メンバー", "조직 구성원"
        ),
        "personal": out.t("个人用户", "Personal user", "個人ユーザー", "개인 사용자"),
    }[workspace.role]
    scope = {
        "personal": out.t(
            "个人空间", "Personal workspace", "個人ワークスペース", "개인 작업 공간"
        ),
        "platform": out.t(
            "全平台", "Entire platform", "プラットフォーム全体", "전체 플랫폼"
        ),
        "organization": out.t(
            "当前组织", "Current organization", "現在の組織", "현재 조직"
        ),
    }[workspace.space]
    count = len(workspace.skills)
    out.section(
        out.t(
            f"{role} · {scope}",
            f"{role} · {scope}",
            f"{role} · {scope}",
            f"{role} · {scope}",
        ),
        out.t(
            f"可用 {count} 项只读技能。当前角色只能访问授权范围内的数据。",
            f"{count} read-only skills. All queries are limited to your authorized scope.",
            f"読み取り専用のスキルは {count} 件です。すべての照会はアクセス権限の範囲内に限られます。",
            f"읽기 전용 스킬은 {count}개입니다. 모든 조회는 부여된 권한 범위로 제한됩니다.",
        ),
        (
            out.t(
                "变更须逐项确认，提交时会重新核对身份和权限。",
                "Changes require individual confirmation and a fresh permission check.",
                "変更のたびに確認と権限の再チェックが必要です。",
                "변경할 때마다 사용자 확인과 권한 재검사가 필요합니다.",
            )
            if workspace.can_propose
            else out.t(
                "当前身份不能通过小闪变更部署或发起压测。",
                "This role cannot change deployments or start benchmarks through the assistant.",
                "このロールでは、アシスタントからデプロイの変更やベンチマークの開始はできません。",
                "이 역할로는 어시스턴트를 통해 배포를 변경하거나 벤치마크를 시작할 수 없습니다.",
            )
        ),
        out.t(
            "偏好归个人所有，同一组织的其他成员也不能读取。",
            "Your preferences are private, including within this organization.",
            "設定は本人だけが参照できます。同じ組織の他のメンバーには表示されません。",
            "설정은 본인만 볼 수 있습니다. 같은 조직의 다른 구성원에게는 표시되지 않습니다.",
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
        out.t(
            f"我能调用的模型 · {count} 个",
            f"Models available to me · {count}",
            f"利用可能なモデル · {count} 件",
            f"사용 가능한 모델 · {count}개",
        ),
        " · ".join(out.label(name) for name in names[:10]),
        (
            out.t(
                "仅列出前 10 个。",
                "Showing the first 10.",
                "先頭の 10 件を表示しています。",
                "처음 10개만 표시합니다.",
            )
            if count > 10
            else ""
        ),
        out.t(
            "这是当前账号可见的推理路由，实际调用还受配额和模型状态限制。",
            "These routes are visible to your account. Availability depends on quota and model state.",
            "このアカウントで表示可能なルートです。ご利用の可否はクォータとモデルの状態によって異なります。",
            "이 계정에서 볼 수 있는 모델 라우트입니다. 사용 가능 여부는 할당량과 모델 상태에 따라 다릅니다.",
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
    label = out.t("我的用量", "My usage", "自分の使用量", "내 사용량")
    if team:
        label = (
            out.t(
                "平台用量",
                "Platform usage",
                "プラットフォームの使用量",
                "플랫폼 사용량",
            )
            if workspace.space == "platform"
            else out.t("组织用量", "Organization usage", "組織の使用量", "조직 사용량")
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
            out.t(
                "我的多媒体用量 · 近 7 天",
                "My media usage · last 7 days",
                "自分のメディア使用量 · 過去 7 日間",
                "내 멀티미디어 사용량 · 최근 7일",
            ),
            out.t(
                f"图片 {images:,} 张 · 视频 {videos:,} 个 · 音频 {seconds:,.1f} 秒 · 合成 {chars:,} 字符",
                f"Images {images:,} · videos {videos:,} · audio {seconds:,.1f} s · speech {chars:,} characters",
                f"画像 {images:,} 枚 · 動画 {videos:,} 本 · 音声 {seconds:,.1f} 秒 · 音声合成 {chars:,} 文字",
                f"이미지 {images:,}장 · 동영상 {videos:,}개 · 오디오 {seconds:,.1f}초 · 음성 합성 {chars:,}자",
            ),
            (
                out.t(
                    f"另有 {unknown:,} 次音频请求未记录时长。",
                    f"{unknown:,} audio requests have no recorded duration.",
                    f"音声リクエスト {unknown:,} 件に再生時間が記録されていません。",
                    f"오디오 요청 {unknown:,}건에 재생 시간이 기록되지 않았습니다.",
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
                f"{label} · 過去 7 日間で {tokens:,} トークン",
                f"{label} · 최근 7일간 {tokens:,}토큰",
            ),
            out.t(
                f"{requests:,} 次请求 · 输入 {incoming:,} · 输出 {outgoing:,}",
                f"{requests:,} requests · input {incoming:,} · output {outgoing:,}",
                f"リクエスト {requests:,} 件 · 入力 {incoming:,} · 出力 {outgoing:,}",
                f"요청 {requests:,}건 · 입력 {incoming:,} · 출력 {outgoing:,}",
            ),
            out.t(
                f"缓存输入 {cached:,} · 占输入 {rate}",
                f"Cached input {cached:,} · {rate} of input",
                f"キャッシュされた入力 {cached:,} · 入力全体の {rate}",
                f"캐시 적중 입력 {cached:,} · 전체 입력의 {rate}",
            ),
            period,
        )
    owner.sources["/usage/breakdown"] = AssistantSource(
        name="/v2/usage/breakdown", summary=period
    )
    out.destinations.append("usage")


def _amount_text(code: str, amount) -> str:
    if not re.fullmatch("[A-Z]{3,8}", code):
        raise ValueError("Bad currency")
    value = Decimal(str(amount))
    if not value.is_finite() or abs(value.adjusted()) > 36:
        raise ValueError("Bad billing amount")
    places = 0 if code in {"JPY", "KRW"} else 2
    if value and value.adjusted() < -places:
        places = max(places, min(-value.as_tuple().exponent, 3 - value.adjusted()))
    with localcontext() as ctx:
        ctx.prec = 64
        rounded = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        return f"{rounded:,.{places}f}"


def _billing(out, data, workspace):
    count = _count(data["line_item_count"])
    original = data["by_currency"]
    target = out.t("CNY", "USD", "JPY", "KRW")
    snapshot = data.get("fx_snapshot") or {}
    settled = (snapshot.get("amounts") or {}).get(target)
    amounts = []
    has_local_total = bool(original) and settled is not None
    if has_local_total:
        text = _amount_text(target, settled)
        amounts.append(out.t(f"{text}元", f"USD {text}", f"{text}円", f"{text}원"))
    else:
        for currency, amount in sorted(original.items()):
            amounts.append(f"{currency} {_amount_text(currency,amount)}")
    title = {
        "owner": out.t("组织", "Organization", "組織", "조직"),
        "admin": out.t("平台", "Platform", "プラットフォーム", "플랫폼"),
    }.get(workspace.role, out.t("个人", "Personal", "個人", "개인"))
    out.section(
        out.t(
            f"本月{title}账单 · {count} 条明细",
            f"{title} bill this month · {count} line items",
            f"{title}の今月の請求 · 明細 {count} 件",
            f"{title}의 이번 달 청구 내역 · 상세 항목 {count}건",
        ),
        " · ".join(amounts[:8])
        or out.t(
            "还没有计费明细。",
            "No billing entries yet.",
            "まだ請求明細はありません。",
            "아직 청구 내역이 없습니다.",
        ),
        (
            out.t(
                "按每笔费用的结算汇率汇总，不含尚未入账的用量。",
                "Each charge uses its own settlement rate. Unposted usage is excluded.",
                "各明細の精算時のレートで集計します。未計上の使用量は含みません。",
                "각 항목의 정산 시점 환율로 합산합니다. 아직 반영되지 않은 사용량은 제외됩니다.",
            )
            if has_local_total and not snapshot.get("without_fx")
            else out.t(
                "按币种分别汇总，未入账的用量不计入本次结果。",
                "Totals by currency. Unposted usage is excluded.",
                "通貨別の合計です。未計上の使用量は含みません。",
                "통화별 합계입니다. 아직 반영되지 않은 사용량은 포함되지 않습니다.",
            )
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
        "clusters": (
            out.t("集群", "Clusters", "クラスター", "클러스터"),
            out.t("节点", "workers", "ワーカーノード", "워커 노드"),
        ),
        "deployments": (
            out.t("模型部署", "Deployments", "デプロイ", "배포"),
            out.t("副本", "replicas", "レプリカ", "복제본"),
        ),
        "routes": (
            out.t("模型路由", "Model routes", "モデルルート", "모델 라우트"),
            out.t("目标", "targets", "ターゲット", "대상"),
        ),
    }[kind]
    if not rows:
        out.section(
            label,
            out.t(
                "当前范围内暂无可见记录。",
                "No visible entries in this workspace.",
                "このワークスペースに表示可能な項目はありません。",
                "이 작업 공간에 조회할 수 있는 항목이 없습니다.",
            ),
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
        out.t(
            "已缩至零副本",
            "scaled to zero",
            "レプリカ数を 0 に設定",
            "복제본 수 0으로 축소",
        )
        if kind == "deployments"
        else out.t(f"未配置{unit}", f"without {unit}", f"{unit}なし", f"{unit} 없음")
    )
    out.section(
        (
            out.t(
                f"{label} · {ready}/{total} 个{unit}就绪",
                f"{label} · {ready}/{total} {unit} ready",
                f"{label} · {unit}の準備完了 {ready}/{total}",
                f"{label} · {unit} 준비 완료 {ready}/{total}",
            )
            if total
            else out.t(
                (
                    f"{label} · {idle}"
                    if kind != "deployments"
                    else "模型部署 · 均已缩至零副本"
                ),
                f"{label} · {idle}",
                f"{label} · {idle}",
                f"{label} · {idle}",
            )
        ),
        out.t(
            f"检查 {len(rows)} 项 · 未完全就绪 {len(issues)} 项 · {idle} {zero} 项",
            f"Checked {len(rows)} · not fully ready {len(issues)} · {idle} {zero}",
            f"確認済み {len(rows)} 件 · 一部未準備 {len(issues)} 件 · {idle} {zero} 件",
            f"확인 {len(rows)}건 · 일부 준비되지 않음 {len(issues)}건 · {idle} {zero}건",
        ),
        " · ".join(issues[:4]),
        (
            out.t(
                f"另有 {extra} 个已就绪副本超出对应角色的目标数，未计入就绪比例。",
                f"{extra} ready replicas above their targets are excluded from this ratio.",
                f"目標数を超えた準備完了レプリカ {extra} 件は、この比率から除外しています。",
                f"목표 수를 초과한 준비 완료 복제본 {extra}개는 이 비율에서 제외했습니다.",
            )
            if extra
            else ""
        ),
        (
            out.t(
                "先查看未就绪项的目标状态和实例事件。",
                "Review the affected targets and instance events.",
                "該当するターゲットとインスタンスのイベントを確認してください。",
                "해당 대상과 인스턴스의 이벤트를 확인하세요.",
            )
            if issues
            else ""
        ),
    )


def _statuses(out, kind, rows):
    if not rows and kind in ("files", "cache"):
        label = (
            out.t("模型文件", "Model files", "モデルファイル", "모델 파일")
            if kind == "files"
            else out.t(
                "缓存服务", "Cache services", "キャッシュサービス", "캐시 서비스"
            )
        )
        out.section(
            label,
            out.t(
                "当前范围内暂无可见记录。",
                "No visible entries in this workspace.",
                "このワークスペースに表示可能な項目はありません。",
                "이 작업 공간에 조회할 수 있는 항목이 없습니다.",
            ),
        )
        return
    states = Counter(row["state"] for row in rows)
    if kind == "files":
        sizes = [row.get("size") for row in rows if _number(row.get("size"))]
        out.section(
            out.t(
                f"模型文件 · {states['ready']}/{len(rows)} 就绪",
                f"Model files · {states['ready']}/{len(rows)} ready",
                f"モデルファイル · 準備完了 {states['ready']}/{len(rows)} 件",
                f"모델 파일 · 준비 완료 {states['ready']}/{len(rows)}개",
            ),
            out.t(
                f"下载中 {states['downloading']} · 失败 {states['error']}",
                f"Downloading {states['downloading']} · failed {states['error']}",
                f"ダウンロード中 {states['downloading']} 件 · 失敗 {states['error']} 件",
                f"다운로드 중 {states['downloading']}개 · 실패 {states['error']}개",
            ),
            (
                out.t(
                    f"已记录大小合计 {_size(sum(sizes))}，覆盖 {len(sizes)} 项。未扣除重复文件，不能当作可释放空间。",
                    f"Recorded size {_size(sum(sizes))} across {len(sizes)} entries. Shared files may overlap. This is not reclaimable space.",
                    f"サイズが記録されている {len(sizes)} 件の合計は {_size(sum(sizes))} です。共有ファイルが重複する場合があるため、解放可能な容量とは異なります。",
                    f"크기가 기록된 {len(sizes)}개 파일의 총 크기는 {_size(sum(sizes))}입니다. 공유 파일이 중복될 수 있어 실제 확보할 수 있는 공간과 다릅니다.",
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
                f"キャッシュサービス · 正常 {good}/{len(rows)} 件",
                f"캐시 서비스 · 정상 {good}/{len(rows)}개",
            ),
            out.t(
                f"异常 {len(bad)} · 状态未知 {unknown}",
                f"Unhealthy {len(bad)} · unknown {unknown}",
                f"異常 {len(bad)} 件 · 不明 {unknown} 件",
                f"이상 {len(bad)}개 · 알 수 없음 {unknown}개",
            ),
            " · ".join(bad[:4]),
        )
    else:
        out.section(
            out.t(
                f"压测任务 · 共 {len(rows)} 项",
                f"Benchmarks · {len(rows)} jobs",
                f"ベンチマーク · ジョブ {len(rows)} 件",
                f"벤치마크 · 작업 {len(rows)}개",
            ),
            out.t(
                f"已完成 {states['completed']} · 运行中 {states['running']} · 失败 {states['error']}",
                f"Completed {states['completed']} · running {states['running']} · failed {states['error']}",
                f"完了 {states['completed']} 件 · 実行中 {states['running']} 件 · 失敗 {states['error']} 件",
                f"완료 {states['completed']}개 · 실행 중 {states['running']}개 · 실패 {states['error']}개",
            ),
            (
                out.t(
                    "可在压测页面设置模型、并发和输入长度，确认后再发起任务。",
                    "Choose a model, concurrency and input length on the benchmark page before confirming a run.",
                    "ベンチマーク画面でモデル、同時実行数、入力長を選び、内容を確認してから実行してください。",
                    "벤치마크 화면에서 모델, 동시 요청 수, 입력 길이를 선택하고 내용을 확인한 후 실행하세요.",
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
        out.unavailable(out.t("当前技能的", "Skill", "スキル", "스킬"))
