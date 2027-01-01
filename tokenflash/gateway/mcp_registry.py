"""Workspace-scoped public documentation tools and short-lived client grants."""

import asyncio
import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from tokenflash.api.tenant import _resolve_effective_org_role
from tokenflash.gateway import policies as rules
from tokenflash.gateway.service_catalog import PILOTS
from tokenflash.gateway.tool_store import clients, events, tools
from tokenflash.schemas.principals import Principal, PrincipalType
from tokenflash.server.db import async_session


@dataclass(frozen=True)
class Identity:
    scope: int
    actor: int
    client: str = ""


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(t: datetime) -> str:
    return t.replace(tzinfo=timezone.utc).isoformat()


def fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def public_client(row) -> dict:
    return dict(
        id=row.id,
        label=row.label,
        slugs=list(row.revisions),
        revisions=dict(row.revisions),
        expires_at=iso(row.expires_at),
        created_at=iso(row.created_at),
        revoked=row.revoked,
        path=f"/v2/gateway/published/{row.id}/mcp",
    )


async def active_member(db, who: Identity) -> bool:
    actor = await db.get(Principal, who.actor)
    if (
        not actor
        or actor.kind != PrincipalType.USER
        or actor.deleted_at
        or not actor.is_active
    ):
        return False
    if who.scope == who.actor:
        return True
    org = await db.get(Principal, who.scope)
    if not org or org.kind != PrincipalType.ORG or org.deleted_at or not org.is_active:
        return False
    return bool(await _resolve_effective_org_role(db, who.actor, who.scope))


async def membership_covers_grant(db, who: Identity, granted_at) -> bool:
    """Require a live membership path which already existed at publication."""
    if who.actor == who.scope:
        return True
    from tokenflash.schemas.principals import PrincipalMembership

    edge = PrincipalMembership.__table__
    indirect = edge.alias()
    principal = Principal.__table__
    direct = sa.select(edge.c.id).where(
        edge.c.parent_principal_id == who.scope,
        edge.c.member_principal_id == who.actor,
        edge.c.deleted_at.is_(None),
        edge.c.created_at <= granted_at,
    )
    via_group = (
        sa.select(edge.c.id)
        .select_from(
            edge.join(
                indirect, edge.c.member_principal_id == indirect.c.parent_principal_id
            ).join(principal, principal.c.id == indirect.c.parent_principal_id)
        )
        .where(
            edge.c.parent_principal_id == who.scope,
            indirect.c.member_principal_id == who.actor,
            edge.c.deleted_at.is_(None),
            indirect.c.deleted_at.is_(None),
            principal.c.deleted_at.is_(None),
            principal.c.kind == PrincipalType.GROUP,
            principal.c.is_active.is_(True),
            edge.c.created_at <= granted_at,
            indirect.c.created_at <= granted_at,
        )
    )
    return (await db.execute(direct.union_all(via_group).limit(1))).first() is not None


async def client_identity(db, profile_id: str, token: str):
    if not re.fullmatch(r"[a-f0-9]{32}", profile_id) or not re.fullmatch(
        r"tfm_[a-zA-Z0-9_-]{43}", token
    ):
        raise PermissionError
    row = (
        await db.execute(sa.select(clients).where(clients.c.id == profile_id))
    ).first()
    if (
        not row
        or not hmac.compare_digest(row.digest, fingerprint(token))
        or row.revoked
        or row.expires_at <= now()
    ):
        raise PermissionError
    return Identity(row.scope_id, row.actor_id, row.id), row.revisions


def tool_view(info: dict, row, who: Identity, policy: dict, manage: bool) -> dict:
    enabled = bool(row and row.enabled and info.get("availability") != "restricted")
    blocked = rules.tool_denied(
        policy, {"name": info["pilot"], "readOnly": True, "slug": info["slug"]}
    )
    return dict(
        slug=info["slug"],
        name=info["name"],
        tool=info["pilot"],
        network=info.get("network", "online"),
        example=info.get("example", ""),
        description=info["description"],
        enabled=enabled,
        allowed=bool(enabled and who.actor in row.user_ids and not blocked),
        blocked=blocked,
        allow_external=bool(enabled and row.allow_external),
        user_ids=row.user_ids if row and manage else [],
        revision=row.revision if row else 0,
        updated_at=iso(row.updated_at) if row else None,
    )


async def available(
    db, who: Identity, manage=False, client_versions=None
) -> list[dict]:
    if not await active_member(db, who):
        if not manage or who.client:
            raise PermissionError
        member = False
    else:
        member = True
    rows = await db.execute(sa.select(tools).where(tools.c.scope_id == who.scope))
    state = {r.slug: r for r in rows}
    _, policy = await rules.load_policies(db)
    result = []
    for slug, info in PILOTS.items():
        entry = tool_view(info, state.get(slug), who, policy, manage)
        entry["allowed"] = (
            entry["allowed"]
            and member
            and await membership_covers_grant(db, who, state[slug].updated_at)
        )
        if client_versions is not None:
            if (
                not entry["allowed"]
                or not entry["allow_external"]
                or client_versions.get(slug) != entry["revision"]
            ):
                continue
            entry = {k: entry[k] for k in ("name", "slug", "tool", "revision")}
        result.append(entry)
    return result


async def external_tools(profile_id: str, token: str) -> list[dict]:
    async with async_session() as db:
        who, versions = await client_identity(db, profile_id, token)
        return await available(db, who, client_versions=versions)


async def issue(db, who: Identity, slugs: list[str], label: str, days: int) -> dict:
    granted = {
        v["slug"]: v["revision"]
        for v in await available(db, who)
        if v["allowed"] and v["allow_external"] and v["slug"] in slugs
    }
    if not granted or len(granted) != len(slugs):
        raise PermissionError
    value = "tfm_" + secrets.token_urlsafe(32)
    pid = uuid4().hex
    created = now()
    await db.execute(
        clients.insert().values(
            id=pid,
            scope_id=who.scope,
            actor_id=who.actor,
            label=label,
            digest=fingerprint(value),
            revisions=granted,
            revoked=False,
            created_at=created,
            expires_at=created + timedelta(days=days),
        )
    )
    row = (
        await db.execute(
            sa.select(clients).where(
                clients.c.id == pid,
                clients.c.scope_id == who.scope,
                clients.c.actor_id == who.actor,
            )
        )
    ).one()
    await admin_event(db, who, "client", "issued", pid)
    await db.commit()
    return {"client": public_client(row), "token": value}


async def admin_event(db, who, slug, reason, client_id="", revision=0):
    await db.execute(
        events.insert().values(
            id=uuid4().hex,
            scope_id=who.scope,
            actor_id=who.actor,
            client_id=client_id,
            source="admin",
            slug=slug,
            revision=revision,
            status="succeeded",
            reason=reason,
            duration_ms=0,
            created_at=now(),
        )
    )


async def recent(db, who, manage):
    query = sa.select(events).where(events.c.scope_id == who.scope)
    if not manage:
        query = query.where(events.c.actor_id == who.actor)
    rows = await db.execute(query.order_by(events.c.created_at.desc()).limit(60))
    return [dict(r._mapping, created_at=iso(r.created_at)) for r in rows]


async def save_grant(db, who: Identity, slug: str, data):
    if slug not in PILOTS or (
        data.enabled and PILOTS[slug].get("availability") == "restricted"
    ):
        raise ValueError("Not a reviewed tool")
    if data.enabled and not data.user_ids:
        raise ValueError("Select at least one member")
    for uid in set(data.user_ids):
        if not await active_member(db, Identity(who.scope, uid)):
            raise PermissionError
    values = dict(
        enabled=data.enabled,
        user_ids=sorted(set(data.user_ids)) if data.enabled else [],
        allow_external=data.enabled and data.allow_external,
        revision=data.revision + 1,
        updated_at=now(),
    )
    if not data.revision:
        await db.execute(tools.insert().values(scope_id=who.scope, slug=slug, **values))
    else:
        ok = await db.execute(
            tools.update()
            .where(
                tools.c.scope_id == who.scope,
                tools.c.slug == slug,
                tools.c.revision == data.revision,
            )
            .values(**values)
        )
        if not ok.rowcount:
            raise RuntimeError("stale_revision")
    await admin_event(
        db,
        who,
        slug,
        "published" if data.enabled else "disabled",
        revision=data.revision + 1,
    )
    await db.commit()
    return {"revision": data.revision + 1}


# Only short, public technical search terms are accepted. No URLs, markup,
# command lines, account identifiers, opaque key material or control characters.
_PUBLIC = re.compile(r"[\w .+#?(),，。？、（）'\-]{1,256}")
_SECRET = re.compile(
    r"(?i)(?:\b(?:sk|ghp|tfm|tokenflash|github_pat)[_-]|bearer\s|private[ _-]?key|password|passwd|secret|密码|密钥|令牌|[a-zA-Z0-9_-]{36,}|\d{8,}|(?:\d{1,3}\.){3}\d{1,3})"
)


def validate_query(value: str, slug: str = "") -> str:
    from tokenflash.gateway.offline_tools import TOOL_NAMES

    # Long quantities are valid for local numeric adapters only. Keep the
    # bounded numeric grammar separate from external, public search queries.
    if slug in TOOL_NAMES and PILOTS[slug].get("network") == "offline":
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9 ,，.+-]{1,256}", value
        ):
            raise ValueError("invalid_parameters")
        return value.strip()
    if (
        not isinstance(value, str)
        or not _PUBLIC.fullmatch(value)
        or _SECRET.search(value)
        or re.search(
            r"(?i)\bwww\.|(?:[a-z0-9-]+\.)+[a-z]{2,}\b|AKIA[A-Z0-9]{16}", value
        )
        or not value.strip()
    ):
        raise ValueError("public_query_required")
    return value.strip()


async def authorize(db, who, slug, revision, token):
    if who.client:
        bound, revs = await client_identity(db, who.client, token)
        if bound != who or revs.get(slug) != revision:
            raise PermissionError
    if slug not in PILOTS or not await active_member(db, who):
        raise PermissionError
    current = (
        await db.execute(
            sa.select(tools).where(tools.c.scope_id == who.scope, tools.c.slug == slug)
        )
    ).first()
    _, policy = await rules.load_policies(db)
    tool = tool_view(PILOTS[slug], current, who, policy, False)
    if (
        not tool["allowed"]
        or not await membership_covers_grant(db, who, current.updated_at)
        or revision != tool["revision"]
        or (who.client and not tool["allow_external"])
    ):
        raise PermissionError
    return policy


async def throttle(db, who):
    # Serialize reservations per actor. Never hold this lock during the remote request.
    await db.execute(
        sa.select(Principal.id).where(Principal.id == who.actor).with_for_update()
    )
    window = events.c.created_at > now() - timedelta(seconds=60)
    used = (
        await db.execute(
            sa.select(
                sa.func.count(),
                sa.func.sum(sa.case((events.c.status == "pending", 1), else_=0)),
            ).where(
                events.c.scope_id == who.scope,
                events.c.actor_id == who.actor,
                window,
                events.c.source != "admin",
                events.c.status != "denied",
            )
        )
    ).one()
    if used[0] >= 20 or (used[1] or 0) >= 2:
        raise ValueError("rate_limited")


async def reserve(who, slug, revision, token, source, call_id, query):
    key = f"{who.scope}:{who.actor}:{who.client}:{call_id}"
    event_id = fingerprint(key)
    row = dict(
        id=event_id,
        scope_id=who.scope,
        actor_id=who.actor,
        client_id=who.client,
        source=source,
        slug=slug if slug in PILOTS else "unknown",
        revision=revision,
        status="pending",
        reason="reserved",
        duration_ms=0,
        created_at=now(),
    )
    async with async_session() as db:
        try:
            await throttle(db, who)
            policy = await authorize(db, who, slug, revision, token)
            clean = rules.apply_tool_text(policy, validate_query(query, slug))
        except (PermissionError, ValueError) as exc:
            reason = "not_authorized" if isinstance(exc, PermissionError) else str(exc)
            row.update(status="denied", reason=reason)
            await db.execute(events.insert().values(**row))
            await db.commit()
            raise
        await db.execute(events.insert().values(**row))
        await db.commit()
    return event_id, clean


async def finish(event_id, who, start, status, reason):
    async with async_session() as db:
        saved = await db.execute(
            events.update()
            .where(
                events.c.id == event_id,
                events.c.scope_id == who.scope,
                events.c.actor_id == who.actor,
                events.c.status == "pending",
            )
            .values(
                status=status,
                reason=reason,
                duration_ms=int(1000 * (time.monotonic() - start)),
            )
        )
        if not saved.rowcount:
            raise PermissionError
        await db.commit()


async def _run_tool(slug: str, text: str) -> str:
    from tokenflash.gateway.public_search import search

    if PILOTS[slug].get("network") != "offline":
        return await asyncio.wait_for(search(slug, text), timeout=12)
    if slug == "nvidia-guides":
        from tokenflash.gateway.nvidia_recipes import lookup

        return lookup(text)
    from tokenflash.gateway.offline_tools import run

    return run(slug, text.replace("，", ","))


async def execute(
    who: Identity,
    slug: str,
    revision: int,
    source: str,
    call_id: str,
    query: str,
    token="",
) -> str:
    start = time.monotonic()
    try:
        event_id, clean = await reserve(
            who, slug, revision, token, source, call_id, query
        )
    except IntegrityError:
        raise ValueError("duplicate_call") from None
    try:
        # A change after reservation must prevent both dispatch and delivery.
        async with async_session() as db:
            policy = await authorize(db, who, slug, revision, token)
            if rules.apply_tool_text(policy, query.strip()) != clean:
                raise PermissionError
        result = await _run_tool(slug, clean)
        async with async_session() as db:
            policy = await authorize(db, who, slug, revision, token)
            if rules.apply_tool_text(policy, query.strip()) != clean:
                raise PermissionError
            result = rules.apply_tool_text(policy, result, output=True)
            if (
                not result
                or len(result.encode()) > 65536
                or rules.result_blocked(policy, result)
            ):
                raise ValueError("result_limit")
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
        await finish(event_id, who, start, "unknown", "interrupted")
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise ValueError("upstream_timeout") from None
    except PermissionError:
        await finish(event_id, who, start, "denied", "authorization_changed")
        raise
    except Exception as exc:
        reason = "upstream_unavailable"
        if isinstance(exc, ValueError) and str(exc) in {
            "result_limit",
            "invalid_parameters",
            "keyword_block",
            "input_limit",
        }:
            reason = str(exc)
        await finish(event_id, who, start, "failed", reason)
        raise ValueError(reason) from None
    await finish(event_id, who, start, "succeeded", "ok")
    return result


async def external_call(
    profile_id: str, token: str, slug: str, query: str, call_id: str
) -> str:
    async with async_session() as db:
        who, versions = await client_identity(db, profile_id, token)
    return await execute(
        who, slug, versions.get(slug, 0), "external", call_id, query, token
    )
