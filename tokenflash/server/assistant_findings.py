"""Render only allow-listed facts. Logs and user-supplied resource names are not Markdown."""

import math
import re
from dataclasses import dataclass, field

from tokenflash.utils.redaction import redact_text

_GIB = 1024**3
_SECTIONS = {"storage": "storage", "network": "networks", "cpu": "cpus"}
_TITLES = {
    "storage": ("存储", "Storage", "ストレージ", "스토리지"),
    "network": ("网络", "Network", "ネットワーク", "네트워크"),
    "cpu": ("CPU", "CPU", "CPU", "CPU"),
}


@dataclass
class Findings:
    zh: bool
    secrets: tuple
    sections: list[str] = field(default_factory=list)
    destinations: list[str] = field(default_factory=list)
    ja: bool = False
    ko: bool = False

    def t(self, zh, en, ja, ko):
        if self.ko:
            return ko
        return ja if self.ja else zh if self.zh else en

    def label(self, value, fallback="—"):
        text = redact_text(str(value or ""), self.secrets)
        # Always displayed as inline code; never allow markup, bidi controls or links.
        text = re.sub(r"[^\w .+:/()-]", " ", text)[:80].strip()
        return f"‘{fallback}’" if not text else f"`{text}`"

    def section(self, title, *details):
        self.sections.append("\n\n".join([f"**{title}**", *filter(None, details)]))

    def message(self):
        return "\n\n".join(self.sections)

    def unavailable(self, title):
        self.section(
            self.t(
                f"{title}数据暂不可用",
                f"{title} data unavailable",
                f"{title}のデータを取得できません",
                f"{title} 데이터를 가져올 수 없습니다",
            ),
            self.t(
                "请检查当前组织的可见范围和服务状态后复查。",
                "Check the current organization's access and service status, then retry.",
                "現在の組織での閲覧権限とサービスの状態を確認して、もう一度お試しください。",
                "현재 조직의 조회 권한과 서비스 상태를 확인한 후 다시 시도하세요.",
            ),
        )

    def coverage(self, page, n=None):
        seen = len(page["items"]) if n is None else n
        total = page["total"]
        if seen == total:
            return ""
        return self.t(
            f"仅检查了可见记录中的 {seen}/{total} 项。结论限于本次样本。",
            f"Checked {seen}/{total} visible records. Results apply only to this sample.",
            f"表示可能な {total} 件のうち {seen} 件を確認しました。結果は確認した範囲に限られます。",
            f"조회 가능한 {total}건 중 {seen}건을 확인했습니다. 결과는 확인한 범위에만 해당합니다.",
        )


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _size(value):
    if not _number(value):
        return "—"
    if 0 < value < _GIB / 100:
        return "<0.01 GiB"
    return f"{value / _GIB:.2f} GiB"


def _rate(value):
    return f"{value:.3f}".rstrip("0").rstrip(".") if _number(value) else "—"


def describe_workers(out, page):
    title = out.t("工作节点", "Workers", "ワーカーノード", "워커 노드")
    if not page:
        out.unavailable(title)
        return
    out.destinations.append("workers")
    rows = page["items"]
    if not rows:
        out.section(
            out.t(
                "当前范围没有可见的工作节点",
                "No visible workers in this scope",
                "この範囲に表示可能なワーカーノードはありません",
                "현재 범위에서 조회할 수 있는 워커 노드가 없습니다",
            )
        )
        return
    not_ready = [w for w in rows if w.get("state") != "ready" or w.get("unreachable")]
    count = f"{len(rows) - len(not_ready)}/{len(rows)}"
    names = "、".join(out.label(w.get("name")) for w in not_ready[:3])
    note = (
        out.t(
            f"{names} 尚未就绪，请先核对节点心跳与连接。",
            f"Not ready: {names}. Check heartbeats and connectivity.",
            f"{names} は準備ができていません。ハートビートと接続状況を確認してください。",
            f"{names} 노드가 준비되지 않았습니다. 하트비트와 연결 상태를 확인하세요.",
        )
        if names
        else ""
    )
    out.section(
        out.t(
            f"工作节点 · {count} 就绪",
            f"Workers · {count} ready",
            f"ワーカーノード · {count} 台が準備完了",
            f"워커 노드 · {count}대 준비 완료",
        ),
        note,
        out.coverage(page),
    )


def _device(row, ready):
    memory = row.get("memory") or {}
    total, used = memory.get("total"), memory.get("used")
    if not _number(total) or not total or not _number(used) or used > total:
        return None
    if row.get("worker_id") not in ready or row.get("maintenance"):
        return None
    alloc = memory.get("allocatable")
    return (row, total - used, alloc if _number(alloc) else None)


def _gpu_name(out, gpu):
    row = gpu[0]
    return f"{out.label(row.get('worker_name'))} · GPU {row.get('index')} · {out.label(row.get('name'))}"


def describe_devices(out, page, workers, *, short):
    if not page or not workers:
        out.unavailable("GPU")
        return
    out.destinations.append("gpus")
    ready = {
        w["id"]
        for w in workers["items"]
        if w.get("state") == "ready" and not w.get("unreachable")
    }
    rows = page["items"]
    devices = [d for row in rows if (d := _device(row, ready))]
    if not devices:
        out.section(
            out.t(
                "暂无可比较的 GPU",
                "No comparable GPUs",
                "比較可能な GPU がありません",
                "비교할 수 있는 GPU가 없습니다",
            ),
            out.t(
                "请检查 GPU 可见范围、节点状态、维护标记及显存采样。",
                "Check GPU visibility, worker status, maintenance and memory telemetry.",
                "GPU の閲覧権限、ワーカーノードの状態、メンテナンスの有無、メモリの監視状況を確認してください。",
                "GPU 조회 권한, 워커 노드 상태, 유지보수 여부 및 메모리 모니터링 상태를 확인하세요.",
            ),
            out.coverage(page),
        )
        return
    devices.sort(key=lambda g: g[1], reverse=True)
    best = devices[0]
    name = _gpu_name(out, best)
    free, alloc = _size(best[1]), _size(best[2])
    top = out.t(
        f"{name} 物理剩余 **{free}**，调度可分配 **{alloc}**。",
        f"{name} has **{free}** physically free and **{alloc}** allocatable.",
        f"{name} の物理空き容量は **{free}**、割り当て可能な容量は **{alloc}** です。",
        f"{name}의 실제 여유 메모리는 **{free}**, 할당 가능한 메모리는 **{alloc}**입니다.",
    )
    parts = [top]
    sched = max(
        (g for g in devices if g[2] is not None), key=lambda g: g[2], default=None
    )
    if sched and sched[2] > 0 and sched is not best:
        candidate = _gpu_name(out, sched)
        parts.append(
            out.t(
                f"按调度可分配量排序，优先看 {candidate}，余量 **{_size(sched[2])}**。",
                f"Most allocatable VRAM is on {candidate} with **{_size(sched[2])}**.",
                f"割り当て可能な VRAM が最も多いのは {candidate} で、**{_size(sched[2])}** です。",
                f"할당 가능한 GPU 메모리가 가장 많은 장치는 {candidate}이며 **{_size(sched[2])}**입니다.",
            )
        )
    if not short:
        lines = [
            out.t(
                f"- {_gpu_name(out, d)}　剩余 {_size(d[1])} · 可分配 {_size(d[2])}",
                f"- {_gpu_name(out, d)}　Free {_size(d[1])} · Allocatable {_size(d[2])}",
                f"- {_gpu_name(out, d)}　空き {_size(d[1])} · 割り当て可能 {_size(d[2])}",
                f"- {_gpu_name(out, d)}　여유 {_size(d[1])} · 할당 가능 {_size(d[2])}",
            )
            for d in devices[1:4]
        ]
        if lines:
            parts.append("\n".join(lines))
        parts.append(
            out.t(
                "物理剩余按总量减去实测用量计算。部署时看调度可分配量，确认资源预留及模型需求。破折号表示缺少数据。",
                "Physical free memory is total minus measured usage. Check allocatable VRAM, reservations and model requirements before deploying. A dash means missing data.",
                "物理空き容量は総容量から実測使用量を引いた値です。デプロイ前に割り当て可能な VRAM、予約容量、モデルの要件を確認してください。ダッシュはデータがないことを示します。",
                "실제 여유 메모리는 총용량에서 측정된 사용량을 뺀 값입니다. 배포 전에 할당 가능한 GPU 메모리, 예약 용량 및 모델 요구 사항을 확인하세요. 대시는 데이터가 없음을 나타냅니다.",
            )
        )
    if len(devices) != page["total"] or any(d[2] is None for d in devices):
        parts.append(
            out.t(
                f"比较范围为 {len(devices)}/{page['total']} 张可见 GPU，仅计入就绪节点上的非维护设备，缺失读数不参与排名。",
                f"Compared {len(devices)}/{page['total']} visible GPUs on ready workers outside maintenance. Missing values are excluded.",
                f"メンテナンス中を除く準備完了のワーカーノードで、表示可能な GPU {page['total']} 枚のうち {len(devices)} 枚を比較しました。欠損値は除外しています。",
                f"유지보수 중이 아닌 준비된 워커 노드에서 조회 가능한 GPU {page['total']}개 중 {len(devices)}개를 비교했습니다. 누락된 값은 제외했습니다.",
            )
        )
    out.section(
        out.t(
            f"物理剩余显存最多 · GPU {best[0].get('index')}",
            f"Most free VRAM · GPU {best[0].get('index')}",
            f"VRAM の空き容量が最大 · GPU {best[0].get('index')}",
            f"여유 GPU 메모리가 가장 많은 장치 · GPU {best[0].get('index')}",
        ),
        *parts,
    )


_FAILURES = {
    "unreachable": (
        "节点不可达，先检查工作节点心跳和连接。",
        "Unreachable. Check worker heartbeats and connectivity.",
        "ワーカーノードに到達できません。ハートビートと接続状況を確認してください。",
        "워커 노드에 연결할 수 없습니다. 하트비트와 연결 상태를 확인하세요.",
    ),
    "oom": (
        "日志提示显存或内存不足，先核对可分配容量，再评估上下文长度和并发。",
        "Memory pressure reported. Check allocatable capacity, context length and concurrency.",
        "メモリ不足が報告されています。割り当て可能な容量、コンテキスト長、同時実行数を確認してください。",
        "메모리 부족이 보고되었습니다. 할당 가능한 용량, 컨텍스트 길이, 동시 요청 수를 확인하세요.",
    ),
    "image": (
        "镜像拉取失败，请检查镜像名称、仓库访问权限和网络。",
        "Image pull failed. Check the image, registry access and connectivity.",
        "イメージを取得できません。名前、レジストリのアクセス権限と接続状況を確認してください。",
        "이미지를 가져올 수 없습니다. 이미지 이름, 레지스트리 접근 권한과 연결 상태를 확인하세요.",
    ),
    "space": (
        "磁盘空间不足，请检查模型目录所在挂载点的可用容量。",
        "Disk full. Check free capacity on the model volume.",
        "ディスクに空きがありません。モデルを保存するボリュームの空き容量を確認してください。",
        "디스크 여유 공간이 없습니다. 모델을 저장하는 볼륨에 남은 공간을 확인하세요.",
    ),
    "error": (
        "实例报错。打开部署详情，核对本次和上次启动日志。",
        "Instance error. Inspect the current and previous startup logs.",
        "インスタンスにエラーが発生しました。デプロイの詳細で今回と前回の起動ログを確認してください。",
        "인스턴스에서 오류가 발생했습니다. 배포 상세 정보에서 이번과 이전 시작 로그를 확인하세요.",
    ),
}


def _failure_kind(row):
    if row.get("state") == "unreachable":
        return "unreachable"
    reason = str(row.get("state_message") or "")[:4096].lower()
    if re.search(r"out of memory|oomkilled|cuda_error_out_of_memory|显存不足", reason):
        return "oom"
    if re.search(r"no space left|disk full|空间不足", reason):
        return "space"
    if re.search(r"imagepullbackoff|failed to pull image|errimagepull", reason):
        return "image"
    return "error"


def describe_instances(out, page, *, short):
    if not page:
        out.unavailable(out.t("实例", "Instance", "インスタンス", "인스턴스"))
        return
    out.destinations.append("deployments")
    rows = page["items"]
    if not rows:
        out.section(
            out.t(
                "当前范围没有可见的模型实例",
                "No visible model instances",
                "表示可能なモデルインスタンスはありません",
                "조회할 수 있는 모델 인스턴스가 없습니다",
            )
        )
        return
    running = sum(r.get("state") == "running" for r in rows)
    failed = [r for r in rows if r.get("state") in {"error", "unreachable"}]
    pending = len(rows) - running - len(failed)
    title = out.t(
        f"模型实例 · {running} 运行中，{pending} 未就绪，{len(failed)} 异常",
        f"Instances · {running} running, {pending} not ready, {len(failed)} failed",
        f"インスタンス · 稼働中 {running} 件、準備未完了 {pending} 件、失敗 {len(failed)} 件",
        f"인스턴스 · 실행 중 {running}개, 준비되지 않음 {pending}개, 실패 {len(failed)}개",
    )
    details = [
        f"- {out.label(row.get('name'))}　{out.t(*_FAILURES[_failure_kind(row)])}"
        for row in failed[: 1 if short else 4]
    ]
    if len(failed) > len(details):
        details.append(
            out.t(
                "- 在模型部署页查看其余异常实例。",
                "- See deployments for the remaining failures.",
                "- その他のエラーはデプロイの詳細をご覧ください。",
                "- 다른 오류는 배포 상세 정보에서 확인하세요.",
            )
        )
    if pending and not short:
        labels = {
            "starting": "启动中",
            "downloading": "下载中",
            "initializing": "初始化中",
            "scheduled": "已调度",
            "analyzing": "分析中",
            "pending": "待调度",
        }
        states_ko = {
            "starting": "시작 중",
            "downloading": "다운로드 중",
            "initializing": "초기화 중",
            "scheduled": "스케줄링 완료",
            "analyzing": "분석 중",
            "pending": "스케줄링 대기 중",
        }
        states_ja = {
            "starting": "起動中",
            "downloading": "ダウンロード中",
            "initializing": "初期化中",
            "scheduled": "スケジュール済み",
            "analyzing": "分析中",
            "pending": "スケジュール待ち",
        }
        other = [
            r for r in rows if r.get("state") not in {"error", "unreachable", "running"}
        ]
        for row in other[:3]:
            state = row.get("state")
            label = out.t(
                labels.get(state, "未就绪"),
                state if state in labels else "not ready",
                states_ja.get(state, "準備未完了"),
                states_ko.get(state, "준비되지 않음"),
            )
            details.append(f"- {out.label(row.get('name'))}　{label}")
    if not details and not short:
        details.append(
            out.t(
                "当前未发现报错或不可达的实例。运行状态不代表每条推理请求都能成功。",
                "No failed or unreachable instances. A running state does not guarantee inference success.",
                "失敗したインスタンスや到達不能なインスタンスはありません。稼働中でも推論に失敗する場合があります。",
                "실패했거나 연결할 수 없는 인스턴스는 없습니다. 실행 중이어도 개별 추론 요청은 실패할 수 있습니다.",
            )
        )
    out.section(title, "\n".join(details), out.coverage(page))


def _reading(out, kind, item, snapshot):
    values = item["metrics"]
    usage = _rate(values.get("usage"))
    pct = f"{usage}%" if usage != "—" else usage
    if kind == "network":
        rx, tx = (_rate(values.get(key)) for key in ("rx_drops", "tx_drops"))
        return out.t(
            f"接收丢包 {rx} 包/秒，发送丢包 {tx} 包/秒，带宽使用率 {pct}",
            f"RX drops {rx}/s, TX drops {tx}/s, bandwidth usage {pct}",
            f"受信ドロップ {rx} 件/秒、送信ドロップ {tx} 件/秒、帯域使用率 {pct}",
            f"수신 패킷 손실 초당 {rx}건, 송신 패킷 손실 초당 {tx}건, 대역폭 사용률 {pct}",
        )
    threshold = (
        snapshot["thresholds"].get(kind) if snapshot.get("threshold_synced") else None
    )
    limit = (
        out.t(
            f"阈值 {threshold}%",
            f"threshold {threshold}%",
            f"しきい値 {threshold}%",
            f"임계값 {threshold}%",
        )
        if _number(threshold)
        else out.t(
            "阈值未同步",
            "threshold not synced",
            "しきい値未同期",
            "임계값 동기화되지 않음",
        )
    )
    if kind == "storage":
        free = _size(values.get("filesystem_avail_bytes"))
        return out.t(
            f"已用 {pct}，{limit}，可用 {free}",
            f"{pct} used, {limit}, {free} available",
            f"使用率 {pct}、{limit}、空き {free}",
            f"사용률 {pct}, {limit}, 여유 {free}",
        )
    load = _rate(values.get("load1"))
    return out.t(
        f"CPU 使用率 {pct}，{limit}，1 分钟负载 {load}",
        f"CPU usage {pct}, {limit}, 1-minute load {load}",
        f"CPU 使用率 {pct}、{limit}、1 分間の平均負荷 {load}",
        f"CPU 사용률 {pct}, {limit}, 1분 평균 부하 {load}",
    )


def _finding(out, worker, kind, snapshot, alert):
    items = snapshot["items"]
    label = alert.get("item")
    item = next((x for x in items if x["key"] == label), None)
    if not label and kind == "cpu" and len(items) == 1:
        item = items[0]
    name = out.label(worker.get("name"))
    if label:
        name += " · " + out.label(label)
    metric = (
        _reading(out, kind, item, snapshot)
        if item and snapshot["status"] == "online"
        else out.label(alert.get("name"))
    )
    state = {
        "firing": out.t("告警中", "Firing", "発生中", "발생 중"),
        "pending": out.t("待确认", "Pending", "保留中", "대기 중"),
        "sample": out.t(
            "采样超阈值，尚未触发",
            "Above threshold, not firing",
            "しきい値を超過、アラート未発生",
            "임계값 초과, 경보 미발생",
        ),
    }[alert["state"]]
    if alert.get("severity") == "critical":
        state = out.t("严重", "Critical", "重大", "심각") + " · " + state
    return f"- **{state}**　{name}　{metric}"


_ADVICE = {
    "storage": (
        "存储方面，先核对模型缓存、镜像和日志占用，确认保留范围后再释放空间。",
        "Check model caches, images and logs. Verify retention requirements before freeing space.",
        "モデルのキャッシュ、イメージ、ログの容量と保存要件を確認してから、空き容量を確保してください。",
        "모델 캐시, 이미지, 로그의 크기와 보존 요건을 확인한 후 공간을 확보하세요.",
    ),
    "network": (
        "网络方面，对照节点与交换机同一时段的丢包、错误和队列计数，判断丢包位置。",
        "Compare NIC and switch drop, error and queue counters over the same interval.",
        "同じ時間帯における NIC とスイッチのパケットドロップ数、エラー数、キューのカウンターを比較してください。",
        "같은 시간대에 네트워크 카드와 스위치에서 기록한 패킷 손실, 오류 및 큐 카운터를 비교하세요.",
    ),
    "cpu": (
        "CPU 方面，对照节点负载和实例并发，定位持续高占用的任务。",
        "Compare worker load with request concurrency to identify sustained CPU demand.",
        "ワーカーノードの負荷とリクエストの同時実行数を比較し、CPU を継続的に使用しているタスクを特定してください。",
        "워커 노드 부하와 동시 요청 수를 비교하고 CPU를 지속적으로 사용하는 작업을 확인하세요.",
    ),
}


def _threshold_crossings(kind, snapshot):
    # An instantaneous reading above the setting is not a firing rule.
    # Prometheus has its own sampling window and hold duration.
    if snapshot.get("status") != "online" or not snapshot.get("threshold_synced"):
        return
    limit = snapshot["thresholds"].get(kind)
    if not _number(limit):
        return
    active = {r.get("item") for r in snapshot.get("alerts", [])}
    for item in snapshot["items"]:
        if item["key"] in active or (kind == "cpu" and None in active):
            continue
        usage = item["metrics"].get("usage")
        if _number(usage) and usage > limit:
            yield {"item": item["key"], "state": "sample", "name": kind}


def _alert_details(out, readings):
    alerts = {}
    missing = 0
    for worker, resource, snapshot in readings:
        if not snapshot or snapshot.get("status") != "online":
            missing += 1
        if not snapshot or snapshot.get("status") not in {"online", "partial"}:
            continue
        for alert in snapshot.get("alerts") or []:
            # Host-wide alerts may occur in all three snapshots.
            key = (worker["id"], alert["name"], alert.get("item"))
            alerts[key] = (worker, resource, snapshot, alert)
        for crossing in _threshold_crossings(resource, snapshot):
            key = (worker["id"], resource, crossing["item"])
            alerts[key] = (worker, resource, snapshot, crossing)
    ordered = sorted(
        alerts.values(),
        key=lambda a: (
            a[3]["state"] != "firing",
            a[3].get("severity") != "critical",
        ),
    )
    if not ordered:
        text = out.t(
            "已返回的监控数据中未发现活动告警。",
            "No active alerts in the returned monitoring data.",
            "取得した監視データに発生中のアラートはありません。",
            "수신한 모니터링 데이터에서 활성 경보가 발견되지 않았습니다.",
        )
        if missing == len(readings):
            text = out.t(
                "未取得完整的主机指标，无法判断是否存在告警。",
                "Host monitoring unavailable. Alert state is unknown.",
                "ホスト監視を利用できないため、アラートの状態は不明です。",
                "호스트 모니터링 데이터를 가져올 수 없어 경보 상태를 확인할 수 없습니다.",
            )
        return 0, missing, [text]
    findings = "\n".join(_finding(out, *args) for args in ordered[:5])
    advice = []
    for _, resource, snapshot, _alert in ordered:
        dest = _SECTIONS[resource]
        out.destinations.append(dest)
        tip = out.t(*_ADVICE[resource])
        if tip not in advice and snapshot.get("status") == "online":
            advice.append(tip)
    if len(ordered) > 5:
        advice.insert(
            0,
            out.t(
                "仅展示前 5 项，其他告警可在资源纳管中查看。",
                "Showing the first 5; see resource management for the rest.",
                "先頭の 5 件を表示しています。残りはリソース管理でご確認ください。",
                "처음 5건만 표시합니다. 나머지는 리소스 관리에서 확인하세요.",
            ),
        )
    return len(ordered), missing, [findings, *advice]


def _host_peaks(out, readings, kind):
    values = []
    for worker, _, snapshot in readings:
        if not snapshot or snapshot.get("status") != "online":
            continue
        for item in snapshot["items"]:
            metrics = item["metrics"]
            usage = metrics.get("usage")
            if _number(usage):
                values.append((usage, worker, item, snapshot))
    if not values:
        return ""
    values.sort(key=lambda v: v[0], reverse=True)
    return "\n".join(
        f"- {out.label(w.get('name'))} · {out.label(item['key'])}　{_reading(out, kind, item, snapshot)}"
        for _, w, item, snapshot in values[:3]
    )


def describe_alerts(out, workers, readings, kind, limit):
    if not workers:
        out.unavailable(out.t("资源监控", "Monitoring", "監視", "모니터링"))
        return
    if not readings:
        if kind != "overview":
            out.section(
                out.t(
                    "当前范围没有可检查的工作节点",
                    "No visible workers to inspect",
                    "点検できるワーカーノードはありません",
                    "점검할 수 있는 워커 노드가 없습니다",
                )
            )
        return
    title = (
        out.t(*_TITLES[kind])
        if kind in _TITLES
        else out.t(
            "资源告警与风险",
            "Resource alerts and risks",
            "リソースのアラートとリスク",
            "리소스 경보 및 위험",
        )
    )
    count, missing, parts = _alert_details(out, readings)
    if kind in _TITLES:
        out.destinations.append(_SECTIONS[kind])
        if not count:
            parts.append(_host_peaks(out, readings, kind))
    if missing:
        parts.append(
            out.t(
                f"{missing}/{len(readings)} 组监控数据不完整，请核对采集服务和节点连接。",
                f"{missing}/{len(readings)} monitoring snapshots incomplete. Check exporters and connectivity.",
                f"{len(readings)} 件の監視スナップショットのうち {missing} 件に欠損があります。エクスポーターと接続状況を確認してください。",
                f"모니터링 스냅샷 {len(readings)}건 중 {missing}건의 데이터가 불완전합니다. 익스포터와 연결 상태를 확인하세요.",
            )
        )
        out.destinations.append("workers")
    if not count and kind == "alerts" and not missing:
        out.destinations.extend(["storage", "networks", "cpus"])
    parts.append(out.coverage(workers, min(limit, len(workers["items"]))))
    if count or not missing:
        title += out.t(f" · {count} 项", f" · {count}", f" · {count}", f" · {count}")
    out.section(title, *parts)
