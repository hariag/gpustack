"""Tests for LDAP/AD double-bind authentication, filter escaping, and group sync."""

from types import SimpleNamespace

import pytest

from tokenflash.api.exceptions import UnauthorizedException
from tokenflash.schemas.principals import AuthProviderEnum
from tokenflash.server.ldap_auth import authenticate_ldap_sync, escape_ldap_filter
from tokenflash.server.settings.authentication import Authentication, _online_config


def test_escape_ldap_filter_neutralizes_rfc4515_metacharacters():
    escaped = escape_ldap_filter("alice)(|(uid=*\\x00")
    assert "(" not in escaped
    assert ")" not in escaped
    assert "*" not in escaped
    assert r"\28" in escaped and r"\29" in escaped and r"\2a" in escaped


@pytest.mark.parametrize("username,password", [("", "secret"), ("   ", "s"), ("u", "")])
def test_ldap_rejects_empty_username_or_password(username, password):
    cfg = SimpleNamespace(ldap_url="ldaps://ldap.example", ldap_user_base_dn="dc=x")
    called = False

    def factory(*_args):
        nonlocal called
        called = True
        raise AssertionError("must not bind")

    with pytest.raises(UnauthorizedException):
        authenticate_ldap_sync(cfg, username, password, connection_factory=factory)
    assert called is False


def test_ldap_double_bind_success_and_groups():
    binds = []

    class FakeConn:
        def __init__(self, user_dn, password):
            self.user_dn = user_dn
            self.password = password
            self.bound = True
            self.entries = []
            binds.append((user_dn, password))

        def search(self, search_base, search_filter, attributes):
            if "ou=users" in search_base:
                self.entries = [
                    {
                        "dn": "uid=alice,ou=users,dc=example,dc=com",
                        "uid": ["alice"],
                        "cn": ["Alice Smith"],
                        "mail": ["alice@example.com"],
                        "memberOf": ["cn=ml-team,ou=groups,dc=example,dc=com"],
                    }
                ]
            else:
                self.entries = [{"cn": ["platform-owners"]}]

        def unbind(self):
            return None

    cfg = SimpleNamespace(
        ldap_url="ldaps://ldap.example.com",
        ldap_bind_dn="cn=svc,dc=example,dc=com",
        ldap_bind_password="svc-password",
        ldap_user_base_dn="ou=users,dc=example,dc=com",
        ldap_user_filter="(&(objectClass=person)(uid={username}))",
        ldap_username_attribute="uid",
        ldap_full_name_attribute="cn",
        ldap_email_attribute="mail",
        ldap_group_base_dn="ou=groups,dc=example,dc=com",
        ldap_group_sync_enabled=True,
    )

    def factory(_cfg, user_dn, password):
        return FakeConn(user_dn, password)

    identity = authenticate_ldap_sync(
        cfg, "alice", "user-pw", connection_factory=factory
    )
    assert identity.username == "alice"
    assert identity.full_name == "Alice Smith"
    assert identity.email == "alice@example.com"
    assert set(identity.groups) == {"ml-team", "platform-owners"}
    assert binds == [
        ("cn=svc,dc=example,dc=com", "svc-password"),
        ("uid=alice,ou=users,dc=example,dc=com", "user-pw"),
    ]


def test_online_authentication_enables_group_sync_and_ldap():
    assert AuthProviderEnum.LDAP.value == "LDAP"
    auth_model = Authentication(
        enabled=True,
        provider="oidc",
        external_auth_groups="groups",
        external_auth_group_sync=True,
        oidc_issuer="https://idp.example.com",
    )
    assert auth_model.external_auth_group_sync is True
    base_cfg = SimpleNamespace(model_copy=lambda update: SimpleNamespace(**update))
    effective = _online_config(base_cfg, auth_model.model_dump())
    assert effective.external_auth_group_sync is True
    assert effective.external_auth_groups == "groups"
