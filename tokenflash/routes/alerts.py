"""Alert channels, rules, and events management API."""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Query, Request
from sqlalchemy import func
from sqlmodel import select

from tokenflash.api.exceptions import (
    BadRequestException,
    ForbiddenException,
    NotFoundException,
)
from tokenflash.api.management_audit import ManagementAudit
from tokenflash.schemas.alerts import (
    AlertChannel,
    AlertChannelCreate,
    AlertChannelPublic,
    AlertChannelsPublic,
    AlertChannelTypeEnum,
    AlertChannelUpdate,
    AlertEvent,
    AlertEventPublic,
    AlertEventsPublic,
    AlertEventStatusEnum,
    AlertRule,
    AlertRuleCreate,
    AlertRulePublic,
    AlertRulesPublic,
    AlertRuleUpdate,
)
from tokenflash.schemas.common import Pagination
from tokenflash.schemas.principals import OrgRole
from tokenflash.server.alert_engine import (
    deliver_to_channel,
    encrypt_channel_secrets,
)
from tokenflash.server.deps import SessionDep, TenantContextDep
from tokenflash.utils.url_security import URLSecurityError, validate_http_url

router = APIRouter()

_PAGE_QUERY = Query(default=1, ge=1)
_PER_PAGE_QUERY = Query(default=50, ge=1, le=200)


def _require_alert_manager(ctx) -> Optional[int]:
    if ctx.is_platform_admin:
        return ctx.current_principal_id
    if ctx.org_role == OrgRole.OWNER and ctx.current_principal_id is not None:
        return ctx.current_principal_id
    raise ForbiddenException(
        message="Managing alerts requires platform admin or organization owner"
    )


def _validate_channel_url(channel_type: str, config: dict) -> None:
    if channel_type == AlertChannelTypeEnum.SMTP.value:
        host = config.get("host")
        if not isinstance(host, str) or not host.strip():
            raise BadRequestException(message="SMTP host is required")
        cleaned_host = host.strip()
        if cleaned_host.lower() == "localhost":
            raise BadRequestException(
                message="SMTP host must not target loopback or internal addresses"
            )
        import ipaddress

        try:
            ip = ipaddress.ip_address(cleaned_host)
        except ValueError:
            ip = None
        if ip is not None and (
            ip.is_loopback
            or ip.is_private
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise BadRequestException(
                message="SMTP host must not target loopback or internal addresses"
            )
        from_addr = config.get("from_address")
        if not isinstance(from_addr, str) or not from_addr.strip():
            raise BadRequestException(message="SMTP from_address is required")
        to_addrs = config.get("to_addresses")
        if (
            not isinstance(to_addrs, list)
            or not to_addrs
            or not all(isinstance(a, str) and a.strip() for a in to_addrs)
        ):
            raise BadRequestException(
                message="SMTP to_addresses must be a non-empty list of addresses"
            )
        return
    url = config.get("url")
    if not isinstance(url, str) or not url.strip():
        raise BadRequestException(message="Webhook URL is required")
    try:
        validate_http_url(
            url, allowed_schemes=("http", "https"), allow_credentials=False
        )
    except URLSecurityError as exc:
        raise BadRequestException(message=str(exc)) from None


async def _validate_channel_ids(
    session, tenant_scope: Optional[int], channel_ids: list[int]
) -> None:
    if not channel_ids:
        return
    unique_ids = list(dict.fromkeys(channel_ids))
    rows = (
        await session.exec(
            select(AlertChannel).where(
                AlertChannel.id.in_(unique_ids),
                AlertChannel.deleted_at.is_(None),
            )
        )
    ).all()
    if len(rows) != len(unique_ids):
        raise BadRequestException(message="Referenced alert channel not found")
    if tenant_scope is not None:
        for ch in rows:
            if ch.owner_principal_id != tenant_scope:
                raise ForbiddenException(
                    message="Cannot attach alert channels from another organization"
                )


def _channel_public(ch: AlertChannel) -> AlertChannelPublic:
    return AlertChannelPublic(
        id=ch.id,
        owner_principal_id=ch.owner_principal_id,
        name=ch.name,
        channel_type=ch.channel_type,
        config=ch.config,
        has_secrets=bool(ch.encrypted_secrets),
        enabled=ch.enabled,
        created_by=ch.created_by,
        created_at=ch.created_at,
        updated_at=ch.updated_at,
    )


def _rule_public(rule: AlertRule) -> AlertRulePublic:
    return AlertRulePublic(
        id=rule.id,
        owner_principal_id=rule.owner_principal_id,
        name=rule.name,
        rule_type=rule.rule_type,
        severity=rule.severity,
        condition=rule.condition,
        channel_ids=rule.channel_ids,
        cooldown_minutes=rule.cooldown_minutes,
        enabled=rule.enabled,
        created_by=rule.created_by,
        created_at=rule.created_at,
        updated_at=rule.updated_at,
    )


def _event_public(ev: AlertEvent) -> AlertEventPublic:
    return AlertEventPublic(
        id=ev.id,
        owner_principal_id=ev.owner_principal_id,
        rule_id=ev.rule_id,
        dedup_key=ev.dedup_key,
        rule_type=ev.rule_type,
        severity=ev.severity,
        title=ev.title,
        message=ev.message,
        payload=ev.payload,
        status=ev.status,
        fired_at=ev.fired_at,
        resolved_at=ev.resolved_at,
        acknowledged_at=ev.acknowledged_at,
        acknowledged_by=ev.acknowledged_by,
        delivery_status=ev.delivery_status,
        delivery_attempts=ev.delivery_attempts,
    )


@router.get("/channels", response_model=AlertChannelsPublic)
async def list_alert_channels(
    session: SessionDep,
    ctx: TenantContextDep,
    page: int = _PAGE_QUERY,
    perPage: int = _PER_PAGE_QUERY,
) -> AlertChannelsPublic:
    tenant_scope = _require_alert_manager(ctx)
    stmt = select(AlertChannel).where(AlertChannel.deleted_at.is_(None))
    if tenant_scope is not None:
        stmt = stmt.where(AlertChannel.owner_principal_id == tenant_scope)
    total = int(
        (await session.exec(select(func.count()).select_from(stmt.subquery()))).one()
        or 0
    )
    rows = (
        await session.exec(
            stmt.order_by(AlertChannel.id.desc())
            .offset((page - 1) * perPage)
            .limit(perPage)
        )
    ).all()
    return AlertChannelsPublic(
        items=[_channel_public(r) for r in rows],
        pagination=Pagination(
            page=page,
            perPage=perPage,
            total=total,
            totalPage=(total + perPage - 1) // perPage if total else 0,
        ),
    )


@router.post("/channels", response_model=AlertChannelPublic, status_code=201)
async def create_alert_channel(
    payload: AlertChannelCreate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> AlertChannelPublic:
    tenant_scope = _require_alert_manager(ctx)
    owner_org = tenant_scope if tenant_scope is not None else payload.owner_principal_id
    _validate_channel_url(payload.channel_type.value, payload.config)
    with ManagementAudit(ctx, "alert_channel.create", request) as audit:
        audit.bind_tenant(owner_org)
        channel = AlertChannel(
            owner_principal_id=owner_org,
            name=payload.name,
            channel_type=payload.channel_type.value,
            config=payload.config,
            encrypted_secrets=encrypt_channel_secrets(payload.secrets),
            enabled=payload.enabled,
            created_by=getattr(ctx.user, "id", None),
        )
        session.add(channel)
        await session.commit()
        await session.refresh(channel)
        audit.record("created", resource=channel)
        return _channel_public(channel)


@router.put("/channels/{channel_id}", response_model=AlertChannelPublic)
async def update_alert_channel(
    channel_id: int,
    payload: AlertChannelUpdate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> AlertChannelPublic:
    tenant_scope = _require_alert_manager(ctx)
    with ManagementAudit(ctx, "alert_channel.update", request) as audit:
        channel = await session.get(AlertChannel, channel_id)
        if channel is None or channel.deleted_at is not None:
            raise NotFoundException(message=f"Alert channel {channel_id} not found")
        if tenant_scope is not None and channel.owner_principal_id != tenant_scope:
            raise ForbiddenException(message="Not permitted to update this channel")
        audit.bind_tenant(channel.owner_principal_id)
        if payload.name is not None:
            channel.name = payload.name
        if payload.config is not None:
            _validate_channel_url(channel.channel_type, payload.config)
            channel.config = payload.config
        if payload.secrets is not None:
            channel.encrypted_secrets = encrypt_channel_secrets(payload.secrets)
        if payload.enabled is not None:
            channel.enabled = payload.enabled
        session.add(channel)
        await session.commit()
        await session.refresh(channel)
        audit.record("updated", resource=channel)
        return _channel_public(channel)


@router.delete("/channels/{channel_id}", status_code=204)
async def delete_alert_channel(
    channel_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> None:
    tenant_scope = _require_alert_manager(ctx)
    with ManagementAudit(ctx, "alert_channel.delete", request) as audit:
        channel = await session.get(AlertChannel, channel_id)
        if channel is None or channel.deleted_at is not None:
            raise NotFoundException(message=f"Alert channel {channel_id} not found")
        if tenant_scope is not None and channel.owner_principal_id != tenant_scope:
            raise ForbiddenException(message="Not permitted to delete this channel")
        audit.bind_tenant(channel.owner_principal_id)
        channel.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(channel)
        await session.commit()
        audit.record("deleted", resource=channel)


@router.post("/channels/{channel_id}/test")
async def test_alert_channel(
    channel_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
) -> dict:
    tenant_scope = _require_alert_manager(ctx)
    channel = await session.get(AlertChannel, channel_id)
    if channel is None or channel.deleted_at is not None:
        raise NotFoundException(message=f"Alert channel {channel_id} not found")
    if tenant_scope is not None and channel.owner_principal_id != tenant_scope:
        raise ForbiddenException(message="Not permitted to test this channel")
    payload = {
        "rule_type": "test",
        "severity": "info",
        "title": "TokenFlash Alert Test",
        "message": "Test notification from TokenFlash Alert Center.",
        "status": "firing",
    }
    try:
        ok, detail = await deliver_to_channel(channel, payload)
        return {"ok": ok, "detail": detail}
    except Exception as exc:
        raise BadRequestException(message=f"Alert delivery failed: {exc}") from None


@router.get("/rules", response_model=AlertRulesPublic)
async def list_alert_rules(
    session: SessionDep,
    ctx: TenantContextDep,
    page: int = _PAGE_QUERY,
    perPage: int = _PER_PAGE_QUERY,
) -> AlertRulesPublic:
    tenant_scope = _require_alert_manager(ctx)
    stmt = select(AlertRule).where(AlertRule.deleted_at.is_(None))
    if tenant_scope is not None:
        stmt = stmt.where(AlertRule.owner_principal_id == tenant_scope)
    total = int(
        (await session.exec(select(func.count()).select_from(stmt.subquery()))).one()
        or 0
    )
    rows = (
        await session.exec(
            stmt.order_by(AlertRule.id.desc())
            .offset((page - 1) * perPage)
            .limit(perPage)
        )
    ).all()
    return AlertRulesPublic(
        items=[_rule_public(r) for r in rows],
        pagination=Pagination(
            page=page,
            perPage=perPage,
            total=total,
            totalPage=(total + perPage - 1) // perPage if total else 0,
        ),
    )


@router.post("/rules", response_model=AlertRulePublic, status_code=201)
async def create_alert_rule(
    payload: AlertRuleCreate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> AlertRulePublic:
    tenant_scope = _require_alert_manager(ctx)
    owner_org = tenant_scope if tenant_scope is not None else payload.owner_principal_id
    await _validate_channel_ids(session, tenant_scope, payload.channel_ids)
    with ManagementAudit(ctx, "alert_rule.create", request) as audit:
        audit.bind_tenant(owner_org)
        rule = AlertRule(
            owner_principal_id=owner_org,
            name=payload.name,
            rule_type=payload.rule_type.value,
            severity=payload.severity.value,
            condition=payload.condition,
            channel_ids=payload.channel_ids,
            cooldown_minutes=payload.cooldown_minutes,
            enabled=payload.enabled,
            created_by=getattr(ctx.user, "id", None),
        )
        session.add(rule)
        await session.commit()
        await session.refresh(rule)
        audit.record("created", resource=rule)
        return _rule_public(rule)


@router.put("/rules/{rule_id}", response_model=AlertRulePublic)
async def update_alert_rule(
    rule_id: int,
    payload: AlertRuleUpdate,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> AlertRulePublic:
    tenant_scope = _require_alert_manager(ctx)
    with ManagementAudit(ctx, "alert_rule.update", request) as audit:
        rule = await session.get(AlertRule, rule_id)
        if rule is None or rule.deleted_at is not None:
            raise NotFoundException(message=f"Alert rule {rule_id} not found")
        if tenant_scope is not None and rule.owner_principal_id != tenant_scope:
            raise ForbiddenException(message="Not permitted to update this rule")
        audit.bind_tenant(rule.owner_principal_id)
        if payload.name is not None:
            rule.name = payload.name
        if payload.severity is not None:
            rule.severity = payload.severity.value
        if payload.condition is not None:
            rule.condition = payload.condition
        if payload.channel_ids is not None:
            await _validate_channel_ids(session, tenant_scope, payload.channel_ids)
            rule.channel_ids = payload.channel_ids
        if payload.cooldown_minutes is not None:
            rule.cooldown_minutes = payload.cooldown_minutes
        if payload.enabled is not None:
            rule.enabled = payload.enabled
        session.add(rule)
        await session.commit()
        await session.refresh(rule)
        audit.record("updated", resource=rule)
        return _rule_public(rule)


@router.delete("/rules/{rule_id}", status_code=204)
async def delete_alert_rule(
    rule_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> None:
    tenant_scope = _require_alert_manager(ctx)
    with ManagementAudit(ctx, "alert_rule.delete", request) as audit:
        rule = await session.get(AlertRule, rule_id)
        if rule is None or rule.deleted_at is not None:
            raise NotFoundException(message=f"Alert rule {rule_id} not found")
        if tenant_scope is not None and rule.owner_principal_id != tenant_scope:
            raise ForbiddenException(message="Not permitted to delete this rule")
        audit.bind_tenant(rule.owner_principal_id)
        rule.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(rule)
        await session.commit()
        audit.record("deleted", resource=rule)


@router.get("/events", response_model=AlertEventsPublic)
async def list_alert_events(
    session: SessionDep,
    ctx: TenantContextDep,
    page: int = _PAGE_QUERY,
    perPage: int = _PER_PAGE_QUERY,
    status: Optional[str] = None,
    severity: Optional[str] = None,
) -> AlertEventsPublic:
    tenant_scope = _require_alert_manager(ctx)
    stmt = select(AlertEvent).where(AlertEvent.deleted_at.is_(None))
    if tenant_scope is not None:
        stmt = stmt.where(AlertEvent.owner_principal_id == tenant_scope)
    if status:
        stmt = stmt.where(AlertEvent.status == status)
    if severity:
        stmt = stmt.where(AlertEvent.severity == severity)
    total = int(
        (await session.exec(select(func.count()).select_from(stmt.subquery()))).one()
        or 0
    )
    rows = (
        await session.exec(
            stmt.order_by(AlertEvent.id.desc())
            .offset((page - 1) * perPage)
            .limit(perPage)
        )
    ).all()
    return AlertEventsPublic(
        items=[_event_public(r) for r in rows],
        pagination=Pagination(
            page=page,
            perPage=perPage,
            total=total,
            totalPage=(total + perPage - 1) // perPage if total else 0,
        ),
    )


@router.post("/events/{event_id}/ack", response_model=AlertEventPublic)
async def acknowledge_alert_event(
    event_id: int,
    session: SessionDep,
    ctx: TenantContextDep,
    request: Request,
) -> AlertEventPublic:
    tenant_scope = _require_alert_manager(ctx)
    with ManagementAudit(ctx, "alert_event.ack", request) as audit:
        event = await session.get(AlertEvent, event_id)
        if event is None or event.deleted_at is not None:
            raise NotFoundException(message=f"Alert event {event_id} not found")
        if tenant_scope is not None and event.owner_principal_id != tenant_scope:
            raise ForbiddenException(message="Not permitted to acknowledge this alert")
        audit.bind_tenant(event.owner_principal_id)
        event.status = AlertEventStatusEnum.ACKNOWLEDGED.value
        event.acknowledged_at = datetime.now(timezone.utc).replace(tzinfo=None)
        event.acknowledged_by = getattr(ctx.user, "id", None)
        session.add(event)
        await session.commit()
        await session.refresh(event)
        audit.record("acknowledged", resource=event)
        return _event_public(event)
