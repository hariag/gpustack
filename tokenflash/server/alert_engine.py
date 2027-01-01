"""Alert engine with SSRF-safe outbound delivery, HMAC signing, and cooldown."""

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import smtplib
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

import httpx
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.schemas.alerts import (
    AlertChannel,
    AlertChannelTypeEnum,
    AlertEvent,
    AlertEventStatusEnum,
    AlertRule,
    AlertRuleTypeEnum,
)
from tokenflash.server.settings.storage import decrypt_secrets, encrypt_secrets
from tokenflash.utils.url_security import (
    URLSecurityError,
    make_ssrf_request_hook,
    validate_http_url,
)

logger = logging.getLogger(__name__)

_SECRET_GROUP_KEY = "alert_channel"
_SECRET_REVISION = 1
_DEFAULT_TIMEOUT_SECONDS = 10.0
_EVAL_INTERVAL_SECONDS = 30.0
_MAX_DELIVERY_ATTEMPTS = 3


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def encrypt_channel_secrets(secrets: Optional[Dict[str, str]]) -> Optional[str]:
    if not secrets:
        return None
    return encrypt_secrets(_SECRET_GROUP_KEY, _SECRET_REVISION, secrets)


def decrypt_channel_secrets(token: Optional[str]) -> Dict[str, str]:
    if not token:
        return {}
    return decrypt_secrets(_SECRET_GROUP_KEY, _SECRET_REVISION, token)


def compute_webhook_signature(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def format_channel_payload(
    channel_type: str, event_payload: Dict[str, Any]
) -> Dict[str, Any]:
    title = event_payload.get("title", "TokenFlash Alert")
    message = event_payload.get("message", "")
    severity = event_payload.get("severity", "warning")
    text = f"[{severity.upper()}] {title}\n{message}"
    if channel_type == AlertChannelTypeEnum.SLACK.value:
        return {"text": text}
    if channel_type == AlertChannelTypeEnum.DINGTALK.value:
        return {"msgtype": "text", "text": {"content": text}}
    if channel_type == AlertChannelTypeEnum.FEISHU.value:
        return {"msg_type": "text", "content": {"text": text}}
    if channel_type == AlertChannelTypeEnum.WECOM.value:
        return {"msgtype": "text", "text": {"content": text}}
    return event_payload


def _validate_smtp_host_ssrf(host: str, port: int) -> None:
    """Block loopback, private, and cloud-metadata SMTP destinations."""
    import ipaddress
    import socket

    validate_http_url(f"http://{host}:{port}", allow_credentials=False)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise URLSecurityError(f"Unable to resolve SMTP host '{host}'") from None
    for info in infos:
        addr_str = info[4][0]
        try:
            ip = ipaddress.ip_address(addr_str)
        except ValueError:
            continue
        if (
            ip.is_loopback
            or ip.is_private
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise URLSecurityError(
                f"SMTP host '{host}' resolves to a disallowed internal address"
            )


def _send_smtp_sync(
    config: Dict[str, Any],
    secrets: Dict[str, str],
    event_payload: Dict[str, Any],
) -> None:
    host = config.get("host")
    port = int(config.get("port", 587))
    sender = config.get("from_address")
    recipients = config.get("to_addresses") or []
    if not host or not sender or not recipients:
        raise ValueError("SMTP channel requires host, from_address, and to_addresses")
    _validate_smtp_host_ssrf(host, port)
    msg = EmailMessage()
    severity_label = event_payload.get("severity", "warning").upper()
    title_text = event_payload.get("title", "Alert")
    msg["Subject"] = f"[{severity_label}] {title_text}"
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(event_payload.get("message", ""))
    use_tls = bool(config.get("use_tls", True))
    with smtplib.SMTP(host, port, timeout=_DEFAULT_TIMEOUT_SECONDS) as smtp:
        if use_tls:
            smtp.starttls()
        username = config.get("username")
        password = secrets.get("password")
        if username and password:
            smtp.login(username, password)
        smtp.send_message(msg)


async def deliver_to_channel(
    channel: AlertChannel,
    event_payload: Dict[str, Any],
    *,
    http_client: Optional[httpx.AsyncClient] = None,
) -> tuple[bool, str]:
    """Deliver one alert payload safely with SSRF checks and HMAC signing."""
    secrets = decrypt_channel_secrets(channel.encrypted_secrets)
    if channel.channel_type == AlertChannelTypeEnum.SMTP.value:
        await asyncio.to_thread(_send_smtp_sync, channel.config, secrets, event_payload)
        return True, "sent"

    url = channel.config.get("url")
    if not isinstance(url, str) or not url.strip():
        raise URLSecurityError("Alert channel webhook URL is required")
    validate_http_url(url, allowed_schemes=("http", "https"), allow_credentials=False)
    body_obj = format_channel_payload(channel.channel_type, event_payload)
    body_bytes = json.dumps(body_obj, sort_keys=True).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    signing_secret = secrets.get("signing_secret") or secrets.get("secret")
    if signing_secret:
        headers["X-TokenFlash-Signature"] = compute_webhook_signature(
            signing_secret, body_bytes
        )

    ssrf_hook = make_ssrf_request_hook(
        block_loopback=True,
        block_private=True,
        block_metadata=True,
    )
    if http_client is not None:
        resp = await http_client.post(url, content=body_bytes, headers=headers)
        resp.raise_for_status()
        return True, f"http_{resp.status_code}"

    async with httpx.AsyncClient(
        timeout=_DEFAULT_TIMEOUT_SECONDS,
        follow_redirects=False,
        event_hooks={"request": [ssrf_hook]},
    ) as client:
        resp = await client.post(url, content=body_bytes, headers=headers)
        resp.raise_for_status()
        return True, f"http_{resp.status_code}"


async def _deliver_event_with_retry(
    session: AsyncSession,
    event: AlertEvent,
    channel_ids: List[int],
    *,
    http_client: Optional[httpx.AsyncClient] = None,
) -> str:
    if not channel_ids:
        return "no_channels"
    ch_stmt = select(AlertChannel).where(
        AlertChannel.id.in_(channel_ids),
        AlertChannel.deleted_at.is_(None),
        AlertChannel.enabled.is_(True),
    )
    if event.owner_principal_id is not None:
        ch_stmt = ch_stmt.where(
            (AlertChannel.owner_principal_id == event.owner_principal_id)
            | AlertChannel.owner_principal_id.is_(None)
        )
    else:
        ch_stmt = ch_stmt.where(AlertChannel.owner_principal_id.is_(None))
    channels = (await session.exec(ch_stmt)).all()
    if not channels:
        return "no_channels"
    payload = {
        "event_id": event.id,
        "rule_type": event.rule_type,
        "severity": event.severity,
        "title": event.title,
        "message": event.message,
        "status": event.status,
        "fired_at": event.fired_at.isoformat() + "Z",
        "payload": event.payload or {},
    }
    any_ok = False
    for channel in channels:
        for attempt in range(1, _MAX_DELIVERY_ATTEMPTS + 1):
            event.delivery_attempts += 1
            try:
                ok, _ = await deliver_to_channel(
                    channel, payload, http_client=http_client
                )
                if ok:
                    any_ok = True
                    break
            except Exception as exc:
                logger.warning(
                    "Alert delivery failed channel=%s attempt=%d error=%s",
                    channel.id,
                    attempt,
                    exc,
                )
                if attempt < _MAX_DELIVERY_ATTEMPTS:
                    await asyncio.sleep(0.05 * (2 ** (attempt - 1)))
    return "sent" if any_ok else "failed"


async def trigger_alert(
    session: AsyncSession,
    *,
    rule_type: str,
    dedup_key: str,
    severity: str,
    title: str,
    message: str,
    owner_principal_id: Optional[int] = None,
    payload: Optional[Dict[str, Any]] = None,
    rule_id: Optional[int] = None,
    cooldown_minutes: int = 15,
    channel_ids: Optional[List[int]] = None,
    deliver: bool = False,
    http_client: Optional[httpx.AsyncClient] = None,
    now: Optional[datetime] = None,
) -> Optional[AlertEvent]:
    """Create a firing alert event respecting cooldown deduplication."""
    ts = now or _utc_now()
    if cooldown_minutes > 0:
        cutoff = ts - timedelta(minutes=cooldown_minutes)
        existing = (
            await session.exec(
                select(AlertEvent).where(
                    AlertEvent.dedup_key == dedup_key,
                    AlertEvent.fired_at >= cutoff,
                    AlertEvent.deleted_at.is_(None),
                )
            )
        ).first()
        if existing is not None:
            return None

    event = AlertEvent(
        owner_principal_id=owner_principal_id,
        rule_id=rule_id,
        dedup_key=dedup_key,
        rule_type=rule_type,
        severity=severity,
        title=title,
        message=message,
        payload=payload,
        status=AlertEventStatusEnum.FIRING.value,
        fired_at=ts,
        delivery_status="pending",
    )
    session.add(event)
    await session.flush()

    target_channels = list(channel_ids or [])
    if not target_channels and deliver:
        rule_stmt = select(AlertRule).where(
            AlertRule.rule_type == rule_type,
            AlertRule.enabled.is_(True),
            AlertRule.deleted_at.is_(None),
        )
        if owner_principal_id is not None:
            rule_stmt = rule_stmt.where(
                (AlertRule.owner_principal_id == owner_principal_id)
                | AlertRule.owner_principal_id.is_(None)
            )
        else:
            rule_stmt = rule_stmt.where(AlertRule.owner_principal_id.is_(None))
        rules = (await session.exec(rule_stmt)).all()
        for rule in rules:
            target_channels.extend(rule.channel_ids or [])
        target_channels = list(dict.fromkeys(target_channels))

    if deliver:
        event.delivery_status = await _deliver_event_with_retry(
            session, event, target_channels, http_client=http_client
        )
        session.add(event)
        await session.flush()
    return event


async def resolve_alert(
    session: AsyncSession, dedup_key: str, now: Optional[datetime] = None
) -> int:
    ts = now or _utc_now()
    rows = (
        await session.exec(
            select(AlertEvent).where(
                AlertEvent.dedup_key == dedup_key,
                AlertEvent.status == AlertEventStatusEnum.FIRING.value,
                AlertEvent.deleted_at.is_(None),
            )
        )
    ).all()
    for event in rows:
        event.status = AlertEventStatusEnum.RESOLVED.value
        event.resolved_at = ts
        session.add(event)
    if rows:
        await session.flush()
    return len(rows)


async def evaluate_worker_offline_alerts(session: AsyncSession) -> int:
    """Emit alerts for workers in NOT_READY state when an enabled rule exists."""
    from tokenflash.schemas.workers import Worker, WorkerStateEnum

    rules = (
        await session.exec(
            select(AlertRule).where(
                AlertRule.rule_type == AlertRuleTypeEnum.WORKER_OFFLINE.value,
                AlertRule.enabled.is_(True),
                AlertRule.deleted_at.is_(None),
            )
        )
    ).all()
    if not rules:
        return 0
    workers = (
        await session.exec(select(Worker).where(Worker.deleted_at.is_(None)))
    ).all()
    fired = 0
    for worker in workers:
        key = f"worker_offline:{worker.id}"
        if worker.state == WorkerStateEnum.NOT_READY:
            for rule in rules:
                evt = await trigger_alert(
                    session,
                    rule_type=rule.rule_type,
                    dedup_key=key,
                    severity=rule.severity,
                    title=f"Worker offline: {worker.name}",
                    message=f"Worker {worker.name} (id={worker.id}) is NOT_READY.",
                    owner_principal_id=rule.owner_principal_id,
                    rule_id=rule.id,
                    cooldown_minutes=rule.cooldown_minutes,
                    channel_ids=rule.channel_ids,
                    payload={"worker_id": worker.id, "worker_name": worker.name},
                    deliver=True,
                )
                if evt is not None:
                    fired += 1
        else:
            await resolve_alert(session, key)
    return fired


async def evaluate_gpu_unhealthy_alerts(session: AsyncSession) -> int:
    """Emit alerts for unhealthy or over-temperature GPU devices."""
    from tokenflash.schemas.workers import Worker

    rules = (
        await session.exec(
            select(AlertRule).where(
                AlertRule.rule_type == AlertRuleTypeEnum.GPU_UNHEALTHY.value,
                AlertRule.enabled.is_(True),
                AlertRule.deleted_at.is_(None),
            )
        )
    ).all()
    if not rules:
        return 0
    workers = (
        await session.exec(select(Worker).where(Worker.deleted_at.is_(None)))
    ).all()
    fired = 0
    for worker in workers:
        status = getattr(worker, "status", None)
        for gpu in getattr(status, "gpu_devices", None) or []:
            idx = getattr(gpu, "index", None)
            if idx is None:
                continue
            key = f"gpu_unhealthy:{worker.id}:{idx}"
            state = str(getattr(gpu, "state", "") or "").lower()
            temp = getattr(gpu, "temperature", None)
            unhealthy = state in ("unhealthy", "error", "fault") or (
                temp is not None and temp >= 90
            )
            if unhealthy:
                for rule in rules:
                    evt = await trigger_alert(
                        session,
                        rule_type=rule.rule_type,
                        dedup_key=key,
                        severity=rule.severity,
                        title=f"GPU unhealthy: {worker.name}:GPU{idx}",
                        message=(
                            f"GPU {idx} on worker {worker.name} "
                            f"(state={state or 'unknown'}, temp={temp})."
                        ),
                        owner_principal_id=rule.owner_principal_id,
                        rule_id=rule.id,
                        cooldown_minutes=rule.cooldown_minutes,
                        channel_ids=rule.channel_ids,
                        payload={
                            "worker_id": worker.id,
                            "worker_name": worker.name,
                            "gpu_index": idx,
                            "temperature": temp,
                        },
                        deliver=True,
                    )
                    if evt is not None:
                        fired += 1
            else:
                await resolve_alert(session, key)
    return fired


async def evaluate_instance_crash_loop_alerts(session: AsyncSession) -> int:
    """Emit alerts for model instances stuck in ERROR or restart loops."""
    from tokenflash.schemas.models import ModelInstance, ModelInstanceStateEnum

    rules = (
        await session.exec(
            select(AlertRule).where(
                AlertRule.rule_type == AlertRuleTypeEnum.INSTANCE_CRASH_LOOP.value,
                AlertRule.enabled.is_(True),
                AlertRule.deleted_at.is_(None),
            )
        )
    ).all()
    if not rules:
        return 0
    instances = (
        await session.exec(
            select(ModelInstance).where(ModelInstance.deleted_at.is_(None))
        )
    ).all()
    fired = 0
    for inst in instances:
        key = f"instance_crash:{inst.id}"
        restarts = int(getattr(inst, "restart_count", 0) or 0)
        is_bad = inst.state == ModelInstanceStateEnum.ERROR or restarts >= 5
        if is_bad:
            for rule in rules:
                evt = await trigger_alert(
                    session,
                    rule_type=rule.rule_type,
                    dedup_key=key,
                    severity=rule.severity,
                    title=f"Instance crash loop: {inst.name}",
                    message=(
                        f"Model instance {inst.name} (id={inst.id}) "
                        f"state={inst.state}, restarts={restarts}."
                    ),
                    owner_principal_id=rule.owner_principal_id,
                    rule_id=rule.id,
                    cooldown_minutes=rule.cooldown_minutes,
                    channel_ids=rule.channel_ids,
                    payload={
                        "model_instance_id": inst.id,
                        "model_instance_name": inst.name,
                        "restart_count": restarts,
                    },
                    deliver=True,
                )
                if evt is not None:
                    fired += 1
        else:
            await resolve_alert(session, key)
    return fired


class AlertEvaluator:
    """Leader-only periodic evaluator for cluster health alert rules."""

    def __init__(self, interval_seconds: float = _EVAL_INTERVAL_SECONDS):
        self._interval = interval_seconds

    async def run(self) -> None:
        from tokenflash.server.db import async_session

        while True:
            try:
                async with async_session() as session:
                    fired = await evaluate_worker_offline_alerts(session)
                    fired += await evaluate_gpu_unhealthy_alerts(session)
                    fired += await evaluate_instance_crash_loop_alerts(session)
                    if fired:
                        await session.commit()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("AlertEvaluator iteration failed")
            await asyncio.sleep(self._interval)
