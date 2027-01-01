"""Emit and persist searchable, hash-chained outcomes for management operations."""

import asyncio
from contextlib import suppress
from datetime import datetime, timezone
import hashlib
import json
import logging
import re
from typing import Any, Dict, Optional, Sequence

from fastapi import Request
from sqlmodel import select
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from tokenflash.api.access_audit import access_event, audit_identity
from tokenflash.api.auth import client_ip_getter
from tokenflash.api.exceptions import HTTPException
from tokenflash.api.tenant import TenantContext
from tokenflash.schemas.management_audit import ManagementAuditLog
from tokenflash.schemas.model_routes import AccessPolicyEnum
from tokenflash.schemas.models import BackendEnum
from tokenflash.schemas.principals import PrincipalType
from tokenflash.server.db import async_session

logger = logging.getLogger(__name__)

_CORRELATION_ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_CLIENT_SOURCES = {"assistant", "external-agent"}
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_AUDITED_PREFIXES = ("/v2/", "/auth/")
_REDACTED_KEY_RE = re.compile(
    r"(?:password|passwd|secret|token|private_key|authorization|api_key|cookie|credential|bind_password)",
    re.IGNORECASE,
)
GENESIS_HASH = "0" * 64

_CONFIG_FIELDS = (
    "cluster_id",
    "replicas",
    "generic_proxy",
    "targets",
    "route_id",
    "model_id",
    "provider_id",
    "weight",
)
_BACKENDS = {item.value for item in BackendEnum}
_ACCESS_POLICIES = {item.value for item in AccessPolicyEnum}
_pending_writes: set[asyncio.Task] = set()


def redact_payload(value: Any, *, depth: int = 0) -> Any:
    """Recursively mask secret-bearing keys before storing audit JSON snapshots."""
    if depth > 8:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        cleaned: Dict[Any, Any] = {}
        for key, item in value.items():
            if isinstance(key, str) and _REDACTED_KEY_RE.search(key):
                cleaned[key] = "[REDACTED]"
            else:
                cleaned[key] = redact_payload(item, depth=depth + 1)
        return cleaned
    if isinstance(value, list):
        return [redact_payload(item, depth=depth + 1) for item in value[:100]]
    if isinstance(value, tuple):
        return [redact_payload(item, depth=depth + 1) for item in value[:100]]
    if isinstance(value, bytes):
        return f"[BYTES:{len(value)}]"
    return value


def _canonical_entry_payload(row: ManagementAuditLog) -> dict:
    created = row.created_at
    if isinstance(created, datetime):
        created_str = created.replace(tzinfo=timezone.utc).isoformat()
    else:
        created_str = str(created)
    return {
        "id": row.id,
        "created_at": created_str,
        "action": row.action,
        "category": row.category,
        "actor_id": row.actor_id,
        "actor_kind": row.actor_kind,
        "actor_ip": row.actor_ip,
        "tenant_principal_id": row.tenant_principal_id,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "http_method": row.http_method,
        "request_path": row.request_path,
        "status_code": row.status_code,
        "result": row.result,
        "before_redacted": row.before_redacted,
        "after_redacted": row.after_redacted,
    }


def compute_entry_hash(prev_hash: str, row_payload: dict) -> str:
    """Compute SHA-256 chain hash over ``prev_hash`` and canonical row JSON."""
    serialized = json.dumps(
        row_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    digest_input = f"{prev_hash}:{serialized}".encode("utf-8")
    return hashlib.sha256(digest_input).hexdigest()


async def seal_pending_audit_logs(
    session, *, batch_size: int = 200, seal_id: Optional[int] = None
) -> int:
    """Seal unhashed audit rows sequentially in ascending ID order (Leader-only)."""
    last_sealed = (
        await session.exec(
            select(ManagementAuditLog)
            .where(ManagementAuditLog.entry_hash.is_not(None))
            .order_by(ManagementAuditLog.id.desc())
            .limit(1)
        )
    ).first()
    prev_hash = last_sealed.entry_hash if last_sealed else GENESIS_HASH
    effective_seal_id = (
        seal_id
        if seal_id is not None
        else ((last_sealed.seal_id or 0) + 1 if last_sealed else 1)
    )
    unsealed = (
        await session.exec(
            select(ManagementAuditLog)
            .where(ManagementAuditLog.entry_hash.is_(None))
            .order_by(ManagementAuditLog.id.asc())
            .limit(batch_size)
        )
    ).all()
    if not unsealed:
        return 0
    for row in unsealed:
        row.prev_hash = prev_hash
        row.entry_hash = compute_entry_hash(prev_hash, _canonical_entry_payload(row))
        row.seal_id = effective_seal_id
        prev_hash = row.entry_hash
        session.add(row)
    await session.commit()
    return len(unsealed)


async def verify_audit_chain(
    session,
    *,
    start_id: Optional[int] = None,
    end_id: Optional[int] = None,
) -> dict:
    """Verify hash-chain integrity across sealed audit log entries."""
    stmt = select(ManagementAuditLog).order_by(ManagementAuditLog.id.asc())
    if start_id is not None:
        stmt = stmt.where(ManagementAuditLog.id >= start_id)
    if end_id is not None:
        stmt = stmt.where(ManagementAuditLog.id <= end_id)
    rows = (await session.exec(stmt)).all()
    checked = 0
    unsealed = 0
    expected_prev: Optional[str] = GENESIS_HASH if start_id is None else None
    for row in rows:
        if row.entry_hash is None:
            unsealed += 1
            continue
        checked += 1
        if expected_prev is None:
            expected_prev = row.prev_hash or GENESIS_HASH
        if row.prev_hash != expected_prev:
            return {
                "valid": False,
                "checked": checked,
                "unsealed": unsealed,
                "first_broken_id": row.id,
            }
        recomputed = compute_entry_hash(row.prev_hash, _canonical_entry_payload(row))
        if row.entry_hash != recomputed:
            return {
                "valid": False,
                "checked": checked,
                "unsealed": unsealed,
                "first_broken_id": row.id,
            }
        expected_prev = row.entry_hash
    return {
        "valid": True,
        "checked": checked,
        "unsealed": unsealed,
        "first_broken_id": None,
    }


async def persist_audit_entry(record: dict) -> None:
    """Write one audit row on an independent session so rollbacks never erase it."""
    try:
        async with async_session() as session:
            entry = ManagementAuditLog(**record)
            session.add(entry)
            await session.commit()
    except Exception:
        logger.warning(
            "Failed to persist management audit log (action=%s)",
            record.get("action"),
            exc_info=True,
        )


def _schedule_persist(record: dict) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(persist_audit_entry(record))
    _pending_writes.add(task)
    task.add_done_callback(_pending_writes.discard)


def _classify_path(method: str, path: str) -> tuple[str, str, Optional[str]]:
    if path.startswith("/auth/"):
        verb = path.rstrip("/").rsplit("/", 1)[-1] or method.lower()
        return f"auth.{verb}", "auth", "session"
    parts = [segment for segment in path.split("/") if segment and segment != "v2"]
    resource = parts[0] if parts else "unknown"
    category = "governance"
    if resource in ("users", "organizations", "groups", "api-keys"):
        category = "iam"
    elif resource in ("clusters", "workers", "worker-pools", "gpu-devices"):
        category = "cluster"
    elif resource in ("models", "model-instances", "model-files", "model-revisions"):
        category = "model"
    elif resource in ("model-routes", "model-providers", "gateway"):
        category = "route"
    elif resource in ("system", "config", "ip-access-rules"):
        category = "settings"
    elif resource in ("billing", "usage"):
        category = "billing"
    return f"{resource}.{method.lower()}", category, resource


def _config_summary(resource: Any) -> dict:
    summary = {}
    for field in _CONFIG_FIELDS:
        value = getattr(resource, field, None)
        if type(value) in (int, bool):
            summary[field] = value
    backend = getattr(resource, "backend", None)
    if isinstance(backend, str) and backend in _BACKENDS:
        summary["backend"] = backend
    policy = getattr(resource, "access_policy", None)
    if isinstance(policy, str) and policy in _ACCESS_POLICIES:
        summary["access_policy"] = policy
    return summary


class ManagementAudit:
    """Record one outcome, using auth context and bounded resource metadata.

    Handlers record a write as soon as its transaction is confirmed. The
    context manager captures a failure before confirmation, including failures
    during validation, without emitting the exception text.
    """

    def __init__(
        self,
        ctx: TenantContext,
        action: str,
        request: Optional[Request],
        resource_id: Optional[int] = None,
        *,
        target_revision: Optional[int] = None,
    ):
        self._ctx = ctx
        self._request = request
        self._action = action
        self._resource_id = resource_id
        self._tenant_id = getattr(ctx, "current_principal_id", None)
        self._target_revision = target_revision
        self._recorded = False

    def __enter__(self) -> "ManagementAudit":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if isinstance(exc, Exception):
            self.record(
                "failed",
                status_code=(
                    exc.status_code
                    if isinstance(exc, (HTTPException, StarletteHTTPException))
                    else 500
                ),
            )

    def bind_tenant(self, tenant_id: Optional[int]) -> None:
        """Set the resource owner after the handler has checked its visibility."""
        self._tenant_id = tenant_id

    def bind_owner(self, resource: Any) -> None:
        """Use an authorized resource's owner as the operation's tenant."""
        self.bind_tenant(getattr(resource, "owner_principal_id", None))

    def record(
        self,
        result: str,
        *,
        resource: Any = None,
        related_targets: Sequence[Any] = (),
        status_code: Optional[int] = None,
    ) -> None:
        """Write the outcome without affecting the business response."""
        if self._recorded:
            return
        self._recorded = True
        try:
            user = getattr(self._ctx, "user", None)
            actor_kind = getattr(user, "kind", None)
            actor_tenant_id = getattr(self._ctx, "current_principal_id", None)
            event = {
                "event": "management_audit",
                "action": self._action,
                "actor_id": getattr(user, "id", None),
                "actor_kind": (
                    actor_kind.value if isinstance(actor_kind, PrincipalType) else None
                ),
                "actor_tenant_id": actor_tenant_id,
                "tenant_id": self._tenant_id,
                "resource_id": getattr(resource, "id", self._resource_id),
                "result": result,
                "config": _config_summary(resource),
            }
            if status_code is not None:
                event["status_code"] = status_code
            if self._target_revision is not None:
                event["target_revision"] = self._target_revision
            if related_targets:
                event["target_count"] = len(related_targets)
                event["target_ids"] = [target.id for target in related_targets[:20]]
            if self._request is not None:
                api_key = getattr(
                    getattr(self._request, "state", None), "api_key", None
                )
                key_id = getattr(api_key, "id", None)
                if type(key_id) is int:
                    event["api_key_id"] = key_id
                source = self._request.headers.get("X-TokenFlash-Source")
                correlation_id = self._request.headers.get(
                    "X-TokenFlash-Correlation-Id"
                )
                if source in _CLIENT_SOURCES:
                    event["client_source"] = source
                if correlation_id and _CORRELATION_ID.fullmatch(correlation_id):
                    event["client_correlation_id"] = correlation_id.lower()
                self._request.state.management_audit_meta = {
                    "action": self._action,
                    "tenant_principal_id": self._tenant_id,
                    "resource_id": (
                        str(event["resource_id"])
                        if event["resource_id"] is not None
                        else None
                    ),
                    "after_redacted": redact_payload(event.get("config") or None),
                }
            model_id = (
                event["resource_id"]
                if self._action.startswith("model.")
                else event["config"].get("model_id")
            )
            logger.info(
                "%s",
                json.dumps(event, separators=(",", ":")),
                extra={
                    "model_id": model_id,
                    "cluster_id": event["config"].get("cluster_id"),
                    "owner_principal_id": self._tenant_id,
                },
            )
        except Exception:
            with suppress(Exception):
                logger.warning(
                    "Failed to emit management audit event (action=%s)", self._action
                )


def _outcome(request: Request, status: int, category: str) -> str:
    failure = getattr(request.state, "audit_login_failure", None)
    if category == "login" and failure in ("denied", "error"):
        return failure
    if status in (401, 403):
        return "denied"
    if status >= 400:
        return "error"
    if category == "login" and request.url.path.endswith("/callback"):
        # Some failed IdP callbacks redirect to the sign-in page with 303.
        if "/logout/" not in request.url.path and not getattr(
            request.state, "audit_actor", None
        ):
            return "denied"
    return "success"


def _audit_path(request: Request, security: bool) -> str:
    path = request.url.path
    if security:
        # access_event only accepts literal segments and numeric IDs.
        return path[:512]
    # Do not save arbitrary user-controlled path components or raw tokens.
    route = getattr(request.scope.get("route"), "path", None)
    if not route:
        return "/auth/" if path.startswith("/auth/") else "/v2/"
    for key, val in request.path_params.items():
        if str(val).isdecimal():
            route = route.replace("{" + key + "}", str(val))
    return route[:512]


def _capture_outcome(request: Request, response) -> None:
    path = request.url.path
    method = request.method.upper()
    status = response.status_code if response is not None else 500
    meta = getattr(request.state, "management_audit_meta", None) or {}
    security = access_event(request, status, meta)
    if security is None:
        if path.startswith("/v2/audit/"):
            return
        if method not in _WRITE_METHODS and status not in (401, 403):
            return
    else:
        meta = security

    action, category, resource_type = _classify_path(method, path)
    category = meta.get("category") or category
    actor = audit_identity(request, category, status)
    api_key = getattr(request.state, "api_key", None)
    actor_ip = None
    with suppress(Exception):
        actor_ip = client_ip_getter(request)
    request_id = (
        response.headers.get("X-TokenFlash-Request-Id")
        if response is not None
        else None
    )
    _schedule_persist(
        {
            "created_at": datetime.now(timezone.utc).replace(tzinfo=None),
            "action": meta.get("action") or action,
            "category": category,
            **actor,
            "actor_ip": actor_ip,
            "user_agent": (
                None
                if security
                else (request.headers.get("user-agent") or "")[:512] or None
            ),
            "api_key_id": getattr(api_key, "id", None),
            "api_key_name": None if security else getattr(api_key, "name", None),
            "tenant_principal_id": meta.get("tenant_principal_id"),
            "tenant_name": meta.get("tenant_name"),
            "resource_type": meta.get("resource_type") or resource_type,
            "resource_id": meta.get("resource_id"),
            "resource_name": meta.get("resource_name"),
            "http_method": method,
            "request_path": _audit_path(request, security is not None),
            "request_id": (
                request_id
                if request_id and _CORRELATION_ID.fullmatch(request_id)
                else None
            ),
            "status_code": status,
            "result": _outcome(request, status, category),
            "before_redacted": redact_payload(meta.get("before_redacted")),
            "after_redacted": redact_payload(meta.get("after_redacted")),
        }
    )


class ManagementAuditMiddleware(BaseHTTPMiddleware):
    """Record one final outcome. A storage failure must not change the response."""

    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith(_AUDITED_PREFIXES):
            return await call_next(request)
        response = None
        try:
            response = await call_next(request)
            return response
        finally:
            try:
                _capture_outcome(request, response)
            except Exception:
                logger.warning("Failed to collect management audit outcome")


class AuditSealer:
    """Leader-only background loop sealing unhashed management audit rows."""

    def __init__(self, interval_seconds: float = 5.0):
        self._interval = interval_seconds

    async def run(self) -> None:
        while True:
            try:
                async with async_session() as session:
                    await seal_pending_audit_logs(session)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning("Audit sealer tick failed (%s)", type(exc).__name__)
            await asyncio.sleep(self._interval)
