"""LDAP and Active Directory authentication, group discovery, and sync helpers."""

import asyncio
from dataclasses import dataclass, field
import logging
import ssl
from typing import Any, Callable, List, Optional
from urllib.parse import urlparse

from tokenflash.api.exceptions import (
    InvalidException,
    ServiceUnavailableException,
    UnauthorizedException,
)

logger = logging.getLogger(__name__)

AD_NESTED_GROUP_OID = "1.2.840.113556.1.4.1941"


def escape_ldap_filter(value: str) -> str:
    """Escape a value for safe interpolation into an RFC 4515 LDAP filter."""
    replacements = {
        "\\": r"\5c",
        "*": r"\2a",
        "(": r"\28",
        ")": r"\29",
        "\x00": r"\00",
    }
    return "".join(replacements.get(ch, ch) for ch in value)


def escape_ldap_dn(value: str) -> str:
    """Escape a value used inside an LDAP DN assertion."""
    return escape_ldap_filter(value)


@dataclass
class LDAPUserIdentity:
    dn: str
    username: str
    full_name: Optional[str] = None
    email: Optional[str] = None
    groups: List[str] = field(default_factory=list)


def _extract_attr(entry: Any, attr_name: Optional[str]) -> Optional[str]:
    if not attr_name:
        return None
    attrs = (
        entry
        if isinstance(entry, dict)
        else getattr(entry, "entry_attributes_as_dict", {})
    )
    raw = attrs.get(attr_name)
    if raw is None:
        return None
    if isinstance(raw, list):
        return str(raw[0]) if raw else None
    return str(raw)


def _extract_group_names(raw_values: Any) -> List[str]:
    if not raw_values:
        return []
    values = raw_values if isinstance(raw_values, list) else [raw_values]
    names: List[str] = []
    for item in values:
        text = str(item).strip()
        if not text:
            continue
        if "=" in text and "," in text:
            first_rdn = text.split(",", 1)[0]
            _, _, val = first_rdn.partition("=")
            if val.strip():
                names.append(val.strip())
                continue
        names.append(text)
    return list(dict.fromkeys(names))


def _default_connection_factory(
    cfg: Any, user_dn: Optional[str], password: Optional[str]
):
    try:
        import ldap3
    except ImportError as exc:
        raise ServiceUnavailableException(
            message="LDAP support requires the 'ldap3' package to be installed"
        ) from exc

    parsed = urlparse(cfg.ldap_url or "")
    if parsed.scheme not in ("ldap", "ldaps") or not parsed.hostname:
        raise InvalidException(message="ldap_url must use ldap:// or ldaps://")
    use_ssl = parsed.scheme == "ldaps"
    port = parsed.port or (636 if use_ssl else 389)
    tls = None
    if use_ssl or getattr(cfg, "ldap_starttls", False):
        ca_cert = getattr(cfg, "ldap_ca_cert", None) or None
        tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_data=ca_cert)
    server = ldap3.Server(
        parsed.hostname,
        port=port,
        use_ssl=use_ssl,
        tls=tls,
        connect_timeout=10,
    )
    conn = ldap3.Connection(
        server,
        user=user_dn,
        password=password,
        auto_bind=False,
        receive_timeout=10,
    )
    conn.open()
    if getattr(cfg, "ldap_starttls", False) and not use_ssl:
        conn.start_tls()
    if user_dn and password:
        if not conn.bind():
            conn.unbind()
            raise UnauthorizedException(message="Invalid LDAP credentials")
    else:
        if not conn.bind():
            conn.unbind()
            raise ServiceUnavailableException(message="LDAP service bind failed")
    return conn


def _search_user_and_groups(conn: Any, cfg: Any, username: str) -> LDAPUserIdentity:
    user_base_dn = getattr(cfg, "ldap_user_base_dn", None)
    if not user_base_dn:
        raise InvalidException(message="ldap_user_base_dn must be configured")
    user_filter_tpl = (
        getattr(cfg, "ldap_user_filter", None)
        or "(&(objectClass=person)(uid={username}))"
    )
    escaped_user = escape_ldap_filter(username)
    user_filter = user_filter_tpl.format(username=escaped_user)

    username_attr = getattr(cfg, "ldap_username_attribute", None) or "uid"
    full_name_attr = getattr(cfg, "ldap_full_name_attribute", None) or "cn"
    email_attr = getattr(cfg, "ldap_email_attribute", None) or "mail"
    requested_attrs = list(
        dict.fromkeys([username_attr, full_name_attr, email_attr, "memberOf"])
    )

    conn.search(
        search_base=user_base_dn,
        search_filter=user_filter,
        attributes=requested_attrs,
    )
    entries = list(getattr(conn, "entries", []) or [])
    if len(entries) != 1:
        raise UnauthorizedException(message="Invalid username or password")

    entry = entries[0]
    dn = entry["dn"] if isinstance(entry, dict) else entry.entry_dn
    if not dn:
        raise UnauthorizedException(message="Invalid username or password")

    resolved_username = _extract_attr(entry, username_attr) or username
    full_name = _extract_attr(entry, full_name_attr)
    email = _extract_attr(entry, email_attr)

    groups: List[str] = []
    if getattr(cfg, "ldap_group_sync_enabled", False):
        attrs = (
            entry
            if isinstance(entry, dict)
            else getattr(entry, "entry_attributes_as_dict", {})
        )
        groups.extend(_extract_group_names(attrs.get("memberOf")))
        group_base_dn = getattr(cfg, "ldap_group_base_dn", None)
        if group_base_dn:
            member_attr = getattr(cfg, "ldap_group_member_attribute", None) or "member"
            name_attr = getattr(cfg, "ldap_group_name_attribute", None) or "cn"
            group_filter_tpl = getattr(cfg, "ldap_group_filter", None)
            if group_filter_tpl:
                group_filter = group_filter_tpl.format(
                    user_dn=escape_ldap_filter(dn),
                    username=escaped_user,
                )
            else:
                group_filter = (
                    f"(|({member_attr}={escape_ldap_filter(dn)})"
                    f"({member_attr}:{AD_NESTED_GROUP_OID}:={escape_ldap_filter(dn)}))"
                )
            conn.search(
                search_base=group_base_dn,
                search_filter=group_filter,
                attributes=[name_attr],
            )
            for group_entry in getattr(conn, "entries", []) or []:
                gname = _extract_attr(group_entry, name_attr)
                if gname:
                    groups.append(gname)
    return LDAPUserIdentity(
        dn=str(dn),
        username=resolved_username,
        full_name=full_name,
        email=email,
        groups=list(dict.fromkeys(groups)),
    )


def authenticate_ldap_sync(
    cfg: Any,
    username: str,
    password: str,
    *,
    connection_factory: Optional[
        Callable[[Any, Optional[str], Optional[str]], Any]
    ] = None,
) -> LDAPUserIdentity:
    """Authenticate a user via two-step service search + user DN bind."""
    if not isinstance(username, str) or not username.strip():
        raise UnauthorizedException(message="Invalid username or password")
    if not isinstance(password, str) or password == "":
        raise UnauthorizedException(message="Invalid username or password")

    clean_user = username.strip()
    factory = connection_factory or _default_connection_factory
    bind_dn = getattr(cfg, "ldap_bind_dn", None) or None
    bind_password = getattr(cfg, "ldap_bind_password", None) or None

    service_conn = factory(cfg, bind_dn, bind_password)
    try:
        identity = _search_user_and_groups(service_conn, cfg, clean_user)
    finally:
        try:
            service_conn.unbind()
        except Exception:
            logger.debug("LDAP service connection unbind failed", exc_info=True)

    user_conn = factory(cfg, identity.dn, password)
    try:
        if not getattr(user_conn, "bound", True):
            raise UnauthorizedException(message="Invalid username or password")
    finally:
        try:
            user_conn.unbind()
        except Exception:
            logger.debug("LDAP user connection unbind failed", exc_info=True)
    return identity


async def authenticate_ldap(
    cfg: Any,
    username: str,
    password: str,
    *,
    connection_factory: Optional[
        Callable[[Any, Optional[str], Optional[str]], Any]
    ] = None,
) -> LDAPUserIdentity:
    """Async wrapper executing blocking LDAP bind/search on a worker thread."""
    return await asyncio.to_thread(
        authenticate_ldap_sync,
        cfg,
        username,
        password,
        connection_factory=connection_factory,
    )


async def test_ldap_connection(
    cfg: Any,
    *,
    connection_factory: Optional[
        Callable[[Any, Optional[str], Optional[str]], Any]
    ] = None,
) -> dict:
    """Verify connectivity and service-account bind against the configured LDAP server."""
    factory = connection_factory or _default_connection_factory

    def _run():
        conn = factory(
            cfg,
            getattr(cfg, "ldap_bind_dn", None) or None,
            getattr(cfg, "ldap_bind_password", None) or None,
        )
        try:
            return {"ok": True, "message": "LDAP connection and bind succeeded."}
        finally:
            try:
                conn.unbind()
            except Exception:
                pass

    return await asyncio.to_thread(_run)


_AD_ACCOUNT_DISABLE_FLAG = 0x2


def _is_ldap_entry_disabled(entry: Any) -> bool:
    raw_uac = _extract_attr(entry, "userAccountControl")
    if not raw_uac:
        return False
    try:
        return bool(int(raw_uac) & _AD_ACCOUNT_DISABLE_FLAG)
    except ValueError:
        return False


def _lookup_ldap_user_status(
    conn: Any, cfg: Any, username: str
) -> tuple[bool, List[str]]:
    """Return ``(is_active, groups)`` for one LDAP user on an open service bind."""
    user_base_dn = getattr(cfg, "ldap_user_base_dn", None)
    if not user_base_dn:
        return True, []
    user_filter_tpl = (
        getattr(cfg, "ldap_user_filter", None)
        or "(&(objectClass=person)(uid={username}))"
    )
    user_filter = user_filter_tpl.format(username=escape_ldap_filter(username))
    conn.search(
        search_base=user_base_dn,
        search_filter=user_filter,
        attributes=["memberOf", "userAccountControl"],
    )
    entries = list(getattr(conn, "entries", []) or [])
    if len(entries) != 1:
        return False, []
    entry = entries[0]
    if _is_ldap_entry_disabled(entry):
        return False, []
    raw_member_of = (
        entry.get("memberOf")
        if isinstance(entry, dict)
        else getattr(entry, "entry_attributes_as_dict", {}).get("memberOf")
    )
    return True, _extract_group_names(raw_member_of)


async def sync_ldap_users_once(
    session: Any,
    cfg: Any,
    *,
    connection_factory: Optional[
        Callable[[Any, Optional[str], Optional[str]], Any]
    ] = None,
) -> dict:
    """Reconcile active LDAP-sourced users and groups against the directory."""
    from sqlmodel import select
    from tokenflash.schemas.principals import AuthProviderEnum
    from tokenflash.schemas.users import User
    from tokenflash.server.services import (
        delete_accessible_model_cache,
        sync_user_group_memberships,
    )

    users = (
        await session.exec(
            select(User).where(
                User.source == AuthProviderEnum.LDAP,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
        )
    ).all()
    if not users:
        return {"checked": 0, "deactivated": 0, "synced_groups": 0}

    factory = connection_factory or _default_connection_factory
    bind_dn = getattr(cfg, "ldap_bind_dn", None) or None
    bind_password = getattr(cfg, "ldap_bind_password", None) or None

    def _query_all():
        conn = factory(cfg, bind_dn, bind_password)
        try:
            return {u.name: _lookup_ldap_user_status(conn, cfg, u.name) for u in users}
        finally:
            try:
                conn.unbind()
            except Exception:
                pass

    results = await asyncio.to_thread(_query_all)
    deactivated = 0
    synced_groups = 0
    group_sync = bool(getattr(cfg, "ldap_group_sync_enabled", False))
    for user in users:
        is_active, groups = results.get(user.name, (True, []))
        if not is_active:
            user.is_active = False
            session.add(user)
            deactivated += 1
            await delete_accessible_model_cache(user.id)
        elif group_sync:
            await sync_user_group_memberships(
                session, user.id, AuthProviderEnum.LDAP, groups
            )
            synced_groups += 1
            await delete_accessible_model_cache(user.id)
    if deactivated or synced_groups:
        await session.commit()
    return {
        "checked": len(users),
        "deactivated": deactivated,
        "synced_groups": synced_groups,
    }


class LdapDirectorySyncer:
    """Leader-only periodic loop for LDAP directory user/group reconciliation."""

    def __init__(self, interval_seconds: float = 300.0):
        self._interval = interval_seconds

    async def run(self) -> None:
        from tokenflash.config.config import get_global_config
        from tokenflash.schemas.principals import AuthProviderEnum
        from tokenflash.server.db import async_session
        from tokenflash.server.settings.authentication import resolve_authentication

        while True:
            try:
                async with async_session() as session:
                    _, cfg = await resolve_authentication(session, get_global_config())
                    if (
                        getattr(cfg, "external_auth_type", None)
                        == AuthProviderEnum.LDAP
                    ):
                        stats = await sync_ldap_users_once(session, cfg)
                        logger.debug("LDAP directory sync completed: %s", stats)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.debug("LdapDirectorySyncer iteration failed", exc_info=True)
            await asyncio.sleep(self._interval)
