"""Session-only management and execution surface for gateway tools."""

import os
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from tokenflash.api.auth import SESSION_COOKIE_NAME
from tokenflash.api.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
)
from tokenflash.api.tenant import TenantContext, get_tenant_context
from tokenflash.gateway import mcp_registry as service
from tokenflash.gateway import policies
from tokenflash.gateway.service_catalog import CATALOG
from tokenflash.gateway.tool_store import clients, policies as versions
from tokenflash.schemas.principals import (
    Principal,
    PrincipalMembership,
    PrincipalType,
    OrgRole,
)
from tokenflash.server.db import async_session


async def session_guard(
    request: Request,
    response: Response,
    ctx: Annotated[TenantContext, Depends(get_tenant_context)],
) -> TenantContext:
    response.headers["Cache-Control"] = "no-store"
    if (
        not request.cookies.get(SESSION_COOKIE_NAME)
        or request.headers.get("authorization")
        or request.headers.get("x-api-key")
        or ctx.user.kind != PrincipalType.USER
        or getattr(request.state, "api_key", None) is not None
    ):
        raise ForbiddenException("An interactive user session is required")
    if request.method != "GET":
        origin = request.headers.get("origin")
        if (
            request.headers.get("x-tokenflash-action") != "1"
            or request.headers.get("sec-fetch-site") == "cross-site"
            or (
                origin
                and urlsplit(origin).netloc.lower()
                != request.headers.get("host", "").lower()
            )
        ):
            raise ForbiddenException("Invalid gateway action origin")
    return ctx


router = APIRouter()
User = Annotated[TenantContext, Depends(session_guard)]


def identity(ctx: TenantContext, scope=None) -> service.Identity:
    user = ctx.user.id
    actual = ctx.current_principal_id if ctx.current_principal_id is not None else user
    if not actual or (scope is not None and actual != scope):
        raise ForbiddenException("Workspace changed. Refresh and try again.")
    return service.Identity(actual, user)


def manager(ctx) -> bool:
    return ctx.is_platform_admin or ctx.org_role == OrgRole.OWNER


class Scoped(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_id: int = Field(gt=0, strict=True)


class Grant(Scoped):
    enabled: bool = Field(strict=True)
    allow_external: bool = Field(strict=True)
    user_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(max_length=100)
    revision: int = Field(ge=0, le=2**31 - 2, strict=True)


class Issue(Scoped):
    label: str = Field(min_length=1, max_length=50)
    slugs: list[str] = Field(min_length=1, max_length=9)
    days: int = Field(ge=1, le=30, strict=True)


class Call(Scoped):
    slug: str = Field(max_length=64)
    source: Literal["assistant", "playground", "console"]
    revision: int = Field(ge=1, le=2**31 - 1, strict=True)
    query: str = Field(min_length=1, max_length=256)
    call_id: UUID


async def guarded(action):
    try:
        return await action
    except PermissionError:
        raise ForbiddenException("No active tool grant in this workspace") from None
    except IntegrityError:
        raise ConflictException("Concurrent change. Refresh and try again.") from None
    except ValueError as exc:
        raise BadRequestException(str(exc)[:96]) from None


@router.get("/mcp/available")
async def tool_list(ctx: User):
    who = identity(ctx)
    async with async_session() as db:
        items = await guarded(service.available(db, who, manager(ctx)))
    return dict(
        scope_id=who.scope, actor_id=who.actor, tools=[i for i in items if i["allowed"]]
    )


@router.get("/mcp")
async def gateway_state(ctx: User):
    who = identity(ctx)
    manage = manager(ctx)
    async with async_session() as db:
        tools = await guarded(service.available(db, who, manage))
        query = sa.select(clients).where(
            clients.c.scope_id == who.scope, clients.c.actor_id == who.actor
        )
        devices = (
            await db.execute(query.order_by(clients.c.created_at.desc()).limit(100))
        ).all()
        audit = await service.recent(db, who, manage)
    return dict(
        scope_id=who.scope,
        actor_id=who.actor,
        personal=who.actor == who.scope,
        can_manage=manage,
        tools=tools,
        external_origin=os.getenv("TOKENFLASH_MCP_ORIGIN", ""),
        catalog=CATALOG,
        clients=[service.public_client(r) for r in devices],
        events=audit,
    )


@router.get("/mcp/members")
async def members(ctx: User):
    if not manager(ctx):
        raise ForbiddenException()
    who = identity(ctx)
    active = sa.select(Principal).where(
        Principal.deleted_at.is_(None),
        Principal.is_active.is_(True),
        Principal.kind == PrincipalType.USER,
    )
    if who.scope == who.actor:
        active = active.where(Principal.id == who.actor)
    else:
        direct = sa.select(PrincipalMembership.member_principal_id).where(
            PrincipalMembership.parent_principal_id == who.scope,
            PrincipalMembership.deleted_at.is_(None),
        )
        groups = sa.select(Principal.id).where(
            Principal.id.in_(direct),
            Principal.kind == PrincipalType.GROUP,
            Principal.deleted_at.is_(None),
            Principal.is_active.is_(True),
        )
        inherited = sa.select(PrincipalMembership.member_principal_id).where(
            PrincipalMembership.parent_principal_id.in_(groups),
            PrincipalMembership.deleted_at.is_(None),
        )
        active = active.where(
            sa.or_(Principal.id.in_(direct), Principal.id.in_(inherited))
        )
    async with async_session() as db:
        items = (
            (await db.execute(active.order_by(Principal.id).limit(1000)))
            .scalars()
            .all()
        )
    return {
        "items": [
            dict(id=p.id, name=p.name or p.display_name or str(p.id)) for p in items
        ]
    }


@router.post("/mcp/tools/{slug}")
async def grant(ctx: User, slug: str, data: Grant):
    if not manager(ctx):
        raise ForbiddenException()
    who = identity(ctx, data.scope_id)
    async with async_session() as db:
        try:
            return await guarded(service.save_grant(db, who, slug, data))
        except RuntimeError as exc:
            if str(exc) == "stale_revision":
                raise ConflictException("stale_revision") from None
            raise


@router.post("/mcp/clients")
async def issue(request: Request, ctx: User, data: Issue):
    if request.url.scheme != "https":
        raise ForbiddenException("HTTPS is required for client enrollment")
    who = identity(ctx, data.scope_id)
    if not data.label.strip() or not data.label.isprintable():
        raise BadRequestException("Invalid label")
    async with async_session() as db:
        return await guarded(
            service.issue(db, who, data.slugs, data.label.strip(), data.days)
        )


@router.post("/mcp/clients/{profile_id}/revoke")
async def revoke(ctx: User, profile_id: str, data: Scoped):
    who = identity(ctx, data.scope_id)
    async with async_session() as db:
        result = await db.execute(
            clients.update()
            .where(
                clients.c.scope_id == who.scope,
                clients.c.actor_id == who.actor,
                clients.c.id == profile_id,
                clients.c.revoked.is_(False),
            )
            .values(revoked=True)
        )
        if not result.rowcount:
            raise ForbiddenException()
        await service.admin_event(db, who, "client", "revoked", profile_id)
        await db.commit()
    return {"revoked": True}


@router.post("/mcp/call")
async def invoke(ctx: User, data: Call):
    who = identity(ctx, data.scope_id)
    result = await guarded(
        service.execute(
            who, data.slug, data.revision, data.source, str(data.call_id), data.query
        )
    )
    return {
        "call_id": str(data.call_id),
        "receipt_id": service.fingerprint(f"{who.scope}:{who.actor}::{data.call_id}"),
        "text": result,
        "slug": data.slug,
    }


def require_admin(ctx):
    if not ctx.is_platform_admin:
        raise ForbiddenException()


@router.get("/plugins")
async def plugin_state(request: Request, ctx: User):
    require_admin(ctx)
    async with async_session() as db:
        revision, policy = await policies.load_policies(db)
        query = sa.select(
            versions.c.revision,
            versions.c.changed,
            versions.c.created_at,
            versions.c.actor_id,
        )
        records = await db.execute(query.order_by(versions.c.revision.desc()).limit(25))
        history = [
            dict(r._mapping, created_at=service.iso(r.created_at)) for r in records
        ]
    cfg = getattr(request.app.state, "server_config", None)
    mode = getattr(getattr(cfg, "gateway_mode", None), "value", None) or getattr(
        cfg, "gateway_mode", None
    )
    enforced_by = "server" if mode == "disabled" else "gateway_bypassed"
    return dict(
        revision=revision,
        items=policies.describe(policy),
        history=history,
        enforced_by=enforced_by,
    )


class Change(policies.PluginUpdate):
    base_revision: int = Field(ge=0)


class Preview(Change):
    text: str = Field(max_length=1024)
    temperature: float = Field(ge=0, le=2)
    max_tokens: int = Field(ge=1, le=1048576)


@router.post("/plugins/{key}/preview")
async def preview_plugin(ctx: User, key: str, data: Preview):
    require_admin(ctx)
    async with async_session() as db:
        rev, prior = await policies.load_policies(db)
    updated = policies.next_policy(prior, key, data, service.iso(service.now()))
    return {
        "revision": rev,
        "before": policies.preview(prior, data),
        "after": policies.preview(updated, data),
    }


async def publish(db, ctx, key, revision, rules):
    try:
        await db.execute(
            versions.insert().values(
                revision=revision + 1,
                actor_id=ctx.user.id,
                changed=key,
                rules=rules,
                created_at=service.now(),
            )
        )
        await db.commit()
    except IntegrityError:
        raise ConflictException("stale_revision") from None
    await policies.broadcast_policy_invalidation()
    return {"revision": revision + 1}


@router.post("/plugins/{key}/publish")
async def publish_plugin(ctx: User, key: str, data: Change):
    require_admin(ctx)
    async with async_session() as db:
        rev, prior = await policies.load_policies(db)
        if rev != data.base_revision:
            raise ConflictException("stale_revision")
        updated = policies.next_policy(prior, key, data, service.iso(service.now()))
        return await publish(db, ctx, key, rev, updated)


class Rollback(BaseModel):
    base_revision: int = Field(ge=1)
    target: int = Field(ge=0)


@router.post("/plugins/rollback")
async def rollback(ctx: User, data: Rollback):
    require_admin(ctx)
    async with async_session() as db:
        rev, _ = await policies.load_policies(db)
        if rev != data.base_revision or data.target >= rev:
            raise ConflictException("stale_revision")
        restored = {}
        if data.target:
            restored = (
                await db.execute(
                    sa.select(versions.c.rules).where(
                        versions.c.revision == data.target
                    )
                )
            ).scalar_one_or_none()
            if restored is None:
                raise BadRequestException("Unknown version")
        updated = {
            item["key"]: dict(
                config=item["config"],
                enabled=item["enabled"],
                revision=rev + 1,
                updated_at=service.iso(service.now()),
            )
            for item in policies.describe(restored)
        }
        return await publish(db, ctx, f"rollback-{data.target}", rev, updated)


@router.get("/mcp/recipes")
async def nvidia_library(ctx: User, language: Literal["zh", "en", "ja", "ko"] = "zh"):
    from tokenflash.gateway.nvidia_recipes import recipes

    identity(ctx)
    return {"items": recipes(language)}
