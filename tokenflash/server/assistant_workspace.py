"""Authorize each assistant workspace on the server and manage opt-in personal preferences."""

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID, uuid4

from fastapi import Request
from jwt import InvalidTokenError
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from tokenflash.api.auth import SESSION_COOKIE_NAME
from tokenflash.api.exceptions import ConflictException, ForbiddenException
from tokenflash.api.tenant import TenantContext
from tokenflash.schemas.assistant import AssistantChatRequest, InspectionKind
from tokenflash.schemas.assistant_workspace import (
    AssistantMemory,
    MemoryView,
    Preferences,
    SaveMemory,
    Workspace,
)
from tokenflash.schemas.principals import OrgRole, PrincipalType
from tokenflash.security import session_revocation_key
from tokenflash.server.db import async_session

HEADER = "X-TokenFlash-Assistant-Scope"
_PERSONAL = ("access", "available_models", "usage", "media")
_OPERATIONS = (
    "overview",
    "alerts",
    "gpu",
    "instances",
    "cpu",
    "storage",
    "network",
    "clusters",
    "deployments",
    "routes",
    "files",
    "cache",
    "benchmarks",
)


def workspace_for(
    ctx: TenantContext, *, session_key: Optional[str] = None
) -> Workspace:
    """Compute grants from the authenticated user, active space and effective role."""
    if ctx.user.kind != PrincipalType.USER or not ctx.user.id:
        raise ForbiddenException(message="A user account is required.")
    principal = ctx.current_principal_id
    if principal is None and not ctx.is_platform_admin:
        raise ForbiddenException(message="An active workspace is required.")
    space = (
        "platform"
        if principal is None
        else "personal" if ctx.current_is_personal_scope else "organization"
    )
    if ctx.is_platform_admin:
        role = "admin"
    elif space == "personal" and principal == ctx.user.id:
        role = "personal"
    elif space == "organization" and ctx.org_role in (OrgRole.OWNER, OrgRole.MEMBER):
        role = ctx.org_role.value
    else:
        raise ForbiddenException(message="An active membership is required.")
    can_propose = role in ("admin", "owner") and space != "personal"
    skills = list(_PERSONAL)
    if can_propose:
        skills.extend(_OPERATIONS)
    # Aggregate admin endpoints can have platform scope even when a workspace
    # is selected. Do not expose those summaries in an admin's act-as view.
    if role != "admin" or space == "platform":
        skills.append("billing")
    if role == "owner" or space == "platform":
        skills.append("team_usage")
    if space == "platform":
        skills.append("health")
    # This is a stale-tab precondition, never an authentication credential.
    stamp = json.dumps(
        [
            ctx.user.id,
            principal,
            space,
            role,
            ctx.org_role,
            sorted(ctx.accessible_cluster_ids),
            sorted(ctx.accessible_cluster_owner_ids),
            session_key,
        ],
        separators=(",", ":"),
    )
    return Workspace(
        scope=hashlib.sha256(stamp.encode()).hexdigest(),
        user_id=ctx.user.id,
        principal_id=principal,
        role=role,
        space=space,
        skills=skills,
        can_propose=can_propose,
    )


def browser_workspace(
    request: Request, ctx: TenantContext, *, bind: bool = True
) -> Workspace:
    # Interactive personal settings must never be inherited by API credentials.
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if (
        getattr(request.state, "session_authenticated", False) is not True
        or getattr(request.state, "api_key", None) is not None
        or not token
        or request.headers.get("authorization")
        or request.headers.get("x-api-key")
    ):
        raise ForbiddenException(message="A signed-in browser session is required.")
    # Bind a tab to one login, including when the same account signs in again.
    # Sliding JWT renewals retain the session id. It never leaves the server.
    try:
        payload = request.app.state.jwt_manager.decode_jwt_token(token)
    except InvalidTokenError:
        raise ForbiddenException(
            message="A valid browser session is required."
        ) from None
    workspace = workspace_for(ctx, session_key=session_revocation_key(payload, token))
    provided = request.headers.get(HEADER)
    if (bind or provided is not None) and provided != workspace.scope:
        raise ConflictException(
            message="Assistant workspace changed. Reopen the assistant."
        )
    return workspace


def check_skill(workspace: Workspace, kind: InspectionKind) -> None:
    if kind not in workspace.skills:
        raise ForbiddenException(
            message="This skill is not available in the current workspace."
        )


def _identity(workspace: Workspace) -> tuple[int, int, str]:
    return (
        workspace.user_id,
        (
            workspace.principal_id
            if workspace.principal_id is not None
            else workspace.user_id
        ),
        f"{workspace.space}.{workspace.role}",
    )


async def _current(session, workspace, *, lock=False):
    user_id, space_id, role = _identity(workspace)
    query = select(AssistantMemory).where(
        AssistantMemory.user_id == user_id,
        AssistantMemory.space_id == space_id,
        AssistantMemory.role == role,
    )
    if lock:
        query = query.with_for_update()
    return (await session.exec(query)).one_or_none()


def _valid(row: Optional[AssistantMemory], now: datetime) -> bool:
    return row is not None and row.expires_at > now


def _view(row: AssistantMemory, workspace: Workspace) -> MemoryView:
    pref = Preferences.model_validate(row.value)
    pref.favorites = [s for s in pref.favorites if s in workspace.skills]
    return MemoryView(
        revision=row.revision, preferences=pref, expires_at=row.expires_at
    )


async def read_memory(workspace: Workspace) -> MemoryView:
    async with async_session() as session:
        row = await _current(session, workspace)
        if not _valid(row, datetime.now(timezone.utc)):
            return MemoryView()
        return _view(row, workspace)


async def purge_expired_memory() -> None:
    """Housekeeping only. Reads always enforce expiry independently of this job."""
    async with async_session() as session:
        await session.execute(
            delete(AssistantMemory).where(
                AssistantMemory.expires_at <= datetime.now(timezone.utc)
            )
        )
        await session.commit()


async def change_memory(
    workspace: Workspace, revision: Optional[UUID], change: Optional[SaveMemory]
) -> MemoryView:
    """Use a per-row version to prevent stale tabs restoring forgotten preferences."""
    if change:
        for skill in change.preferences.favorites:
            check_skill(workspace, skill)
    async with async_session() as session:
        row = await _current(session, workspace, lock=True)
        now = datetime.now(timezone.utc)
        actual = UUID(row.revision) if _valid(row, now) else None
        if revision != actual:
            raise ConflictException(
                message="Preferences changed. Refresh before editing."
            )
        if change is None:
            if row:
                await session.delete(row)
                await session.commit()
            return MemoryView()
        if row is None:
            user_id, space_id, role = _identity(workspace)
            row = AssistantMemory(user_id=user_id, space_id=space_id, role=role)
        row.value = change.preferences.model_dump(mode="json")
        if change.days is not None:
            row.expires_at = now + timedelta(days=change.days)
        elif actual is None:
            raise ConflictException(message="Choose how long to keep new preferences.")
        row.revision = str(uuid4())
        result = _view(row, workspace)
        session.add(row)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            raise ConflictException(
                message="Preferences changed. Refresh before editing."
            ) from None
        return result


async def active_preferences(
    workspace: Workspace, revision: Optional[UUID]
) -> Optional[Preferences]:
    if not revision:
        return None
    memory = await read_memory(workspace)
    if (
        memory.revision != revision
        or not memory.preferences
        or memory.preferences.paused
    ):
        return None
    return memory.preferences


async def prepare_turn(
    request: Request, ctx: TenantContext, chat: AssistantChatRequest
) -> None:
    if chat.temporary:
        chat.conversation_id = None
        chat.context = None
    if (
        not chat.workspace_scope
        and not chat.memory_revision
        and HEADER not in request.headers
        and not getattr(getattr(request, "state", None), "session_authenticated", False)
    ):
        return
    workspace = browser_workspace(request, ctx)
    if workspace.scope != chat.workspace_scope:
        raise ConflictException(
            message="Assistant workspace changed. Start a new conversation."
        )
    # External providers, untrusted files and private turns receive no personal preferences.
    if chat.temporary or chat.restrict_tools or chat.selection.source != "deployment":
        return
    pref = await active_preferences(workspace, chat.memory_revision)
    if pref:
        chat._answer_style = pref.style
        chat._answer_language = pref.language


def answer_instruction(chat: AssistantChatRequest) -> str:
    """Only predefined instructions are eligible for the system prompt."""
    language = {
        "auto": "",
        "zh": "Answer in Simplified Chinese.",
        "ja": "Answer in Japanese.",
        "ko": "Answer in Korean.",
        "en": "Answer in English.",
    }[chat._answer_language]
    style = {
        "default": "",
        "brief": "Lead with the conclusion. Keep the answer brief.",
        "steps": "Give the conclusion, evidence and numbered next steps.",
    }[chat._answer_style]
    return "".join("\n" + text for text in (language, style) if text)
