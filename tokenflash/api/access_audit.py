"""Security events derived from server-side identity and resolved management routes.

No request body, query parameters, cookies or forwarded organization headers are
read here.  The allowlist deliberately excludes model and inference endpoints.
"""

import re
from typing import Optional

from fastapi import Request

from tokenflash.schemas.principals import PrincipalType

LOGIN_PATHS = {
    "/auth/login": "auth.login",
    "/auth/ldap/login": "auth.ldap",
    "/auth/oidc/callback": "auth.oidc",
    "/auth/saml/callback": "auth.saml",
    "/auth/cas/callback": "auth.cas",
    "/auth/logout": "auth.logout",
    "/auth/saml/logout/callback": "auth.saml_logout",
}
# Full route matches prevent an unrelated subresource (particularly model
# grants and frontend polling endpoints) from becoming an access event.
_IAM = (
    (r"organizations/\d+/members(?:/\d+)?", "membership"),
    (r"organizations(?:/\d+(?:/summary)?)?", "organization"),
    (r"groups/\d+/members(?:/\d+)?", "group_member"),
    (r"groups(?:/\d+)?", "group"),
    (r"users/\d+/activation", "activation"),
    (r"users/\d+/memberships", "user_membership"),
    (r"users(?:/\d+)?", "user"),
    (r"api-keys/\d+/rotate", "key_rotation"),
    (r"api-keys(?:/\d+)?", "api_key"),
    (r"ip-access-rules(?:/\d+)?", "ip_rule"),
    (r"request-priority-classes(?:/\d+)?", "priority"),
    (r"clusters/\d+/access(?:/\d+)?", "cluster_access"),
    (r"system/settings/authentication(?:/test)?", "authentication"),
    (r"user-directory", "user_directory"),
    (r"organization-directory", "org_directory"),
)
_RULES = [(re.compile("/v2/" + pattern), kind) for pattern, kind in _IAM]
# These operate on platform identities even if an admin has selected an org.
_GLOBAL = {
    "user",
    "activation",
    "user_membership",
    "group",
    "group_member",
    "priority",
    "authentication",
    "organization",
    "org_directory",
    "profile",
    "password",
}
_VERBS = {
    "GET": "read",
    "POST": "create",
    "DELETE": "delete",
    "PATCH": "update",
    "PUT": "update",
}
_SCOPE_READS = re.compile(
    r"/v2/(?:billing/(?:rates|report|charges|invoices|cost-centers|budgets|subscriptions)"
    r"|quotas|rate-limits|cloud-credentials|ip-access-rules/test)"
)
_AUDIT_PATHS = re.compile(r"/v2/audit/(?:management|access)(?:/export|/verify)?")
_LOGIN_NAME = re.compile(r"[\w.@+\-]{1,128}")


def remember_login_attempt(request: Request, name: str) -> None:
    """A submitted identifier is never treated as an authenticated account."""
    if (
        hasattr(request, "state")
        and _LOGIN_NAME.fullmatch(name)
        and not name.startswith(("tokenflash_", "sk-"))
    ):
        request.state.audit_attempt = name


def remember_actor(request: Request, user) -> None:
    """Snapshot identity before later session rollback or ORM expiration."""
    if not hasattr(request, "state"):
        return
    kind = getattr(user, "kind", None)
    request.state.audit_actor = (
        getattr(user, "id", None),
        getattr(user, "name", None),
        kind.value if isinstance(kind, PrincipalType) else None,
    )


def audit_identity(request: Request, category: str, status: int) -> dict:
    state = request.state
    actor = getattr(state, "audit_actor", None)
    if not actor and getattr(state, "user", None) is not None:
        remember_actor(request, state.user)
        actor = state.audit_actor
    user_id, name, kind = actor or (None, None, None)
    if (
        category == "login"
        and (status >= 400 or getattr(state, "audit_login_failure", None))
        and not request.url.path.endswith("logout")
    ):
        user_id, name, kind = None, getattr(state, "audit_attempt", None) or name, None
    return {
        "actor_id": user_id,
        "actor_name": name[:255] if isinstance(name, str) else None,
        "actor_kind": kind,
    }


def bind_change(
    request: Optional[Request],
    target_id: int,
    target_name: Optional[str] = None,
    *,
    before: Optional[dict] = None,
    after: Optional[dict] = None,
    owner_id: Optional[int] = None,
    tenant_name: Optional[str] = None,
) -> None:
    """Handlers provide only authorized target metadata and role/flag deltas."""
    if request is None:
        return
    request.state.permission_change = {
        "resource_id": str(target_id),
        "resource_name": target_name[:255] if target_name else None,
        "before_redacted": _fields(before),
        "after_redacted": _fields(after),
        "tenant_principal_id": owner_id,
        "tenant_name": tenant_name[:255] if tenant_name else None,
    }


def _fields(values: Optional[dict]) -> Optional[dict]:
    allowed = {"role", "is_active", "is_admin", "member_count", "member_ids"}
    return {k: v for k, v in (values or {}).items() if k in allowed} or None


def _tenant(request: Request, kind: str, ids: list[int], status: int):
    ctx = getattr(request.state, "tenant_context", None)
    selected = getattr(ctx, "current_principal_id", None)
    if kind in ("membership", "organization") and ids:
        # A path is not evidence that the caller can access its target.
        if 200 <= status < 300 or selected == ids[0]:
            return ids[0]
        return None
    if kind in _GLOBAL:
        return None
    return selected


def _access_target(path: str, method: str, status: int) -> Optional[str]:
    if path == "/auth/update-password":
        return "password"
    if path == "/v2/users/me" and method == "PUT":
        return "profile"
    if _AUDIT_PATHS.fullmatch(path):
        if status in (401, 403):
            return "audit"
        if path.endswith("/export") and method == "POST":
            return "export"
        if path.endswith("/verify"):
            return "verify"
        # Reading an audit page must not change the counters on that page.
        return None
    if _SCOPE_READS.fullmatch(path) and (method == "GET" or path.endswith("/test")):
        return path.split("/")[2].replace("-", "_")
    return next((kind for rx, kind in _RULES if rx.fullmatch(path)), None)


def _verb(kind: str, method: str) -> str:
    if kind in ("key_rotation", "password"):
        return "update"
    return _VERBS[method]


def access_event(request: Request, status: int, meta: dict) -> Optional[dict]:
    """Return the security projection, or None for an operational request."""
    method, path = request.method.upper(), request.url.path.rstrip("/")
    if method not in _VERBS:
        return None
    if path in LOGIN_PATHS:
        return {
            "action": LOGIN_PATHS[path],
            "category": "login",
            "resource_type": "session",
            "tenant_principal_id": None,
        }
    kind = _access_target(path, method, status)
    if not kind:
        return None
    ids = [int(i) for i in path.split("/") if i.isdecimal() and len(i) <= 18]
    read = (
        method == "GET"
        or kind in {"audit", "export", "verify"}
        or path.endswith("/test")
    )
    result = {
        "action": f"{kind}.{'read' if read else _verb(kind, method)}",
        "category": "access" if read else "permission",
        "resource_type": kind,
        "resource_id": str(ids[-1]) if ids else None,
        "tenant_principal_id": _tenant(request, kind, ids, status),
    }
    if meta.get("action") == "ip.denied":
        result.update(
            action="ip.denied",
            category="access",
            resource_type="ip_access_rule",
            resource_id=meta.get("resource_id"),
            tenant_principal_id=None,
        )
    elif kind == "ip_rule" and meta:
        for key in ("tenant_principal_id", "resource_id"):
            if key in meta:
                result[key] = meta[key]
    if 200 <= status < 300:
        result.update(getattr(request.state, "permission_change", None) or {})
    return result
