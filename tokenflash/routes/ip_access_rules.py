"""CRUD and simulation endpoints for three-tier inbound IP access rules."""

from typing import Optional

from fastapi import APIRouter, Request
from sqlmodel import select

from tokenflash.api.auth import client_ip_getter
from tokenflash.api.exceptions import (
    ForbiddenException,
    InvalidException,
    NotFoundException,
)
from tokenflash.api.management_audit import ManagementAudit
from tokenflash.schemas.api_keys import ApiKey
from tokenflash.schemas.common import DatabaseId
from tokenflash.schemas.ip_access_rules import (
    IPAccessRule,
    IPAccessRuleCreate,
    IPAccessRulePublic,
    IPAccessRulesList,
    IPAccessRuleUpdate,
    IPAccessTestRequest,
    IPAccessTestResult,
    IPRuleScopeEnum,
)
from tokenflash.schemas.model_routes import ModelRoute
from tokenflash.schemas.principals import OrgRole
from tokenflash.security_ip import (
    broadcast_ip_rules_invalidation,
    check_platform_lockout,
    evaluate_ip_access,
    load_ip_rules_snapshot,
)
from tokenflash.server.deps import SessionDep, TenantContextDep

router = APIRouter()


def _to_public(row: IPAccessRule) -> IPAccessRulePublic:
    return IPAccessRulePublic(
        id=row.id,
        scope_type=IPRuleScopeEnum(row.scope_type),
        scope_id=row.scope_id,
        owner_principal_id=row.owner_principal_id,
        rule_type=row.rule_type,
        cidr=row.cidr,
        priority=row.priority,
        description=row.description,
        enabled=row.enabled,
        created_by=row.created_by,
    )


async def _resolve_scope_owner(
    session, ctx, scope_type: IPRuleScopeEnum, scope_id: Optional[int]
) -> Optional[int]:
    if scope_type == IPRuleScopeEnum.PLATFORM:
        if not ctx.is_platform_admin:
            raise ForbiddenException(
                message="Only platform admins can manage platform IP rules"
            )
        return None
    if scope_id is None:
        raise InvalidException(message="scope_id is required for non-platform rules")
    if scope_type == IPRuleScopeEnum.ORGANIZATION:
        owner_id = scope_id
    elif scope_type == IPRuleScopeEnum.API_KEY:
        key = await ApiKey.one_by_id(session, scope_id)
        if key is None or key.deleted_at is not None:
            raise NotFoundException(message="API key not found")
        owner_id = key.owner_principal_id
    elif scope_type == IPRuleScopeEnum.MODEL_ROUTE:
        route = await ModelRoute.one_by_id(session, scope_id)
        if route is None or route.deleted_at is not None:
            raise NotFoundException(message="Model route not found")
        owner_id = route.owner_principal_id
    else:
        raise InvalidException(message=f"Unsupported scope_type: {scope_type}")

    if not ctx.is_platform_admin:
        if ctx.org_role != OrgRole.OWNER or ctx.current_principal_id != owner_id:
            raise ForbiddenException(
                message="Insufficient permission for IP rule scope"
            )
    return owner_id


@router.get("", response_model=IPAccessRulesList)
async def list_ip_access_rules(
    session: SessionDep,
    ctx: TenantContextDep,
    scope_type: Optional[IPRuleScopeEnum] = None,
    scope_id: Optional[DatabaseId] = None,
) -> IPAccessRulesList:
    """List IP access rules visible to the caller."""
    stmt = select(IPAccessRule).where(IPAccessRule.deleted_at.is_(None))
    if not ctx.is_platform_admin:
        if ctx.org_role != OrgRole.OWNER or ctx.current_principal_id is None:
            raise ForbiddenException(
                message="IP access rules require platform admin or organization owner"
            )
        stmt = stmt.where(IPAccessRule.owner_principal_id == ctx.current_principal_id)
    if scope_type is not None:
        stmt = stmt.where(IPAccessRule.scope_type == scope_type.value)
    if scope_id is not None:
        stmt = stmt.where(IPAccessRule.scope_id == scope_id)
    stmt = stmt.order_by(IPAccessRule.priority.asc(), IPAccessRule.id.asc())
    rows = (await session.exec(stmt)).all()
    return IPAccessRulesList(items=[_to_public(r) for r in rows])


@router.post("", response_model=IPAccessRulePublic)
async def create_ip_access_rule(
    request: Request,
    body: IPAccessRuleCreate,
    session: SessionDep,
    ctx: TenantContextDep,
) -> IPAccessRulePublic:
    """Create a new IP access rule with platform self-lockout protection."""
    owner_id = await _resolve_scope_owner(session, ctx, body.scope_type, body.scope_id)
    with ManagementAudit(ctx, "ip_access_rule.create", request) as audit:
        audit.bind_tenant(owner_id)
        row = IPAccessRule(
            scope_type=body.scope_type.value,
            scope_id=(
                None if body.scope_type == IPRuleScopeEnum.PLATFORM else body.scope_id
            ),
            owner_principal_id=owner_id,
            rule_type=body.rule_type.value,
            cidr=body.cidr,
            priority=body.priority,
            description=body.description,
            enabled=body.enabled,
            created_by=ctx.user.id,
        )
        cfg = getattr(request.app.state, "server_config", None)
        if body.scope_type == IPRuleScopeEnum.PLATFORM and body.enabled:
            snapshot = await load_ip_rules_snapshot(session, cfg, use_cache=False)
            existing = (
                await session.exec(
                    select(IPAccessRule).where(
                        IPAccessRule.scope_type == IPRuleScopeEnum.PLATFORM.value,
                        IPAccessRule.deleted_at.is_(None),
                    )
                )
            ).all()
            caller_ip = client_ip_getter(request)
            if check_platform_lockout(caller_ip, snapshot.config, [*existing, row]):
                raise InvalidException(
                    message="This rule would lock out your current IP address"
                )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        await broadcast_ip_rules_invalidation()
        await load_ip_rules_snapshot(session, cfg, use_cache=False)
        audit.record("created", resource=row)
        return _to_public(row)


@router.put("/{rule_id}", response_model=IPAccessRulePublic)
async def update_ip_access_rule(
    rule_id: int,
    request: Request,
    body: IPAccessRuleUpdate,
    session: SessionDep,
    ctx: TenantContextDep,
) -> IPAccessRulePublic:
    """Update an existing IP access rule."""
    row = await IPAccessRule.one_by_id(session, rule_id)
    if row is None or row.deleted_at is not None:
        raise NotFoundException(message="IP access rule not found")
    owner_id = await _resolve_scope_owner(
        session, ctx, IPRuleScopeEnum(row.scope_type), row.scope_id
    )
    cfg = getattr(request.app.state, "server_config", None)
    with ManagementAudit(ctx, "ip_access_rule.update", request) as audit:
        audit.bind_tenant(owner_id)
        updates = body.model_dump(exclude_unset=True)
        for field, val in updates.items():
            if hasattr(val, "value"):
                val = val.value
            setattr(row, field, val)
        if row.scope_type == IPRuleScopeEnum.PLATFORM.value:
            snapshot = await load_ip_rules_snapshot(session, cfg, use_cache=False)
            others = (
                await session.exec(
                    select(IPAccessRule).where(
                        IPAccessRule.scope_type == IPRuleScopeEnum.PLATFORM.value,
                        IPAccessRule.deleted_at.is_(None),
                        IPAccessRule.enabled.is_(True),
                        IPAccessRule.id != row.id,
                    )
                )
            ).all()
            candidate_rules = [*others, row] if row.enabled else list(others)
            caller_ip = client_ip_getter(request)
            if check_platform_lockout(caller_ip, snapshot.config, candidate_rules):
                raise InvalidException(
                    message="This update would lock out your current IP address"
                )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        await broadcast_ip_rules_invalidation()
        await load_ip_rules_snapshot(session, cfg, use_cache=False)
        audit.record("updated", resource=row)
        return _to_public(row)


@router.delete("/{rule_id}")
async def delete_ip_access_rule(
    rule_id: int,
    request: Request,
    session: SessionDep,
    ctx: TenantContextDep,
):
    """Soft-delete an IP access rule with platform self-lockout protection."""
    row = await IPAccessRule.one_by_id(session, rule_id)
    if row is None or row.deleted_at is not None:
        raise NotFoundException(message="IP access rule not found")
    owner_id = await _resolve_scope_owner(
        session, ctx, IPRuleScopeEnum(row.scope_type), row.scope_id
    )
    cfg = getattr(request.app.state, "server_config", None)
    with ManagementAudit(ctx, "ip_access_rule.delete", request) as audit:
        audit.bind_tenant(owner_id)
        if row.scope_type == IPRuleScopeEnum.PLATFORM.value and row.enabled:
            snapshot = await load_ip_rules_snapshot(session, cfg, use_cache=False)
            remaining = (
                await session.exec(
                    select(IPAccessRule).where(
                        IPAccessRule.scope_type == IPRuleScopeEnum.PLATFORM.value,
                        IPAccessRule.deleted_at.is_(None),
                        IPAccessRule.enabled.is_(True),
                        IPAccessRule.id != row.id,
                    )
                )
            ).all()
            caller_ip = client_ip_getter(request)
            if check_platform_lockout(caller_ip, snapshot.config, list(remaining)):
                raise InvalidException(
                    message="Deleting this rule would lock out your current IP address"
                )
        await row.delete(session, soft=True)
        await broadcast_ip_rules_invalidation()
        await load_ip_rules_snapshot(session, cfg, use_cache=False)
        audit.record("deleted", resource=row)
        return {"id": rule_id, "deleted": True}


@router.post("/test", response_model=IPAccessTestResult)
async def test_ip_access_rule(
    request: Request,
    body: IPAccessTestRequest,
    session: SessionDep,
    ctx: TenantContextDep,
) -> IPAccessTestResult:
    """Evaluate a candidate IP address against the currently active rules."""
    if not ctx.is_platform_admin and (
        ctx.org_role != OrgRole.OWNER or ctx.current_principal_id is None
    ):
        raise ForbiddenException(
            message="IP access testing requires platform admin or organization owner"
        )
    org_id = body.org_id if ctx.is_platform_admin else ctx.current_principal_id
    cfg = getattr(request.app.state, "server_config", None)
    snapshot = await load_ip_rules_snapshot(session, cfg, use_cache=False)
    decision = evaluate_ip_access(
        body.ip,
        snapshot,
        org_id=org_id,
        api_key_id=body.api_key_id,
        route_id=body.route_id,
    )
    return IPAccessTestResult(
        allowed=decision.allowed,
        matched_rule_id=decision.matched_rule_id,
        matched_scope=decision.matched_scope,
        reason=decision.reason,
    )
