"""Cross-scope MCP execution and policy tests with an in-memory SQL store.

Only principal lookups and outbound HTTP are substituted. Exercise the registry's
real SQL predicates, unique constraints, reservation commits and policy reloads.
No platform database, live credentials or network are used.
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import sqlalchemy as sa

from tokenflash.gateway import mcp_registry as registry
from tokenflash.gateway import policies, public_search, tool_store
from tokenflash.schemas.principals import Principal, PrincipalType

LEARN = "microsoft-learn"
AWS = "aws-knowledge"
ALICE = registry.Identity(10, 1)
BOB = registry.Identity(10, 2)
OTHER_ORG = registry.Identity(20, 1)
QUERY = "Azure AI"
RESULT = "Public documentation"


class _Workspace:
    def __init__(self, connection):
        self.connection = connection
        self.members = {(1, 10), (2, 10), (1, 20), (3, 20)}
        self.people = {
            i: SimpleNamespace(
                kind=PrincipalType.ORG if i in (10, 20) else PrincipalType.USER,
                deleted_at=None,
                is_active=True,
            )
            for i in (1, 2, 3, 10, 20)
        }
        self.search = AsyncMock(return_value=RESULT)

    async def get(self, model, key):
        assert model is Principal
        return self.people.get(key)

    async def execute(self, stmt):
        return self.connection.execute(stmt)

    async def commit(self):
        self.connection.commit()

    @asynccontextmanager
    async def session(self):
        try:
            yield self
        finally:
            self.connection.rollback()

    async def grant(
        self,
        who=ALICE,
        slug=LEARN,
        *,
        users=None,
        revision=0,
        external=True,
        enabled=True,
    ):
        change = SimpleNamespace(
            revision=revision,
            enabled=enabled,
            allow_external=external,
            user_ids=users if users is not None else [who.actor],
        )
        return await registry.save_grant(self, who, slug, change)

    async def issue(self, who=ALICE, slugs=(LEARN,)):
        result = await registry.issue(self, who, list(slugs), "test", 1)
        return result["client"]["id"], result["token"]

    async def policy(self, key, config):
        rev, prior = await policies.load_policies(self)
        change = policies.PluginUpdate(
            enabled=True, config=config, revision=prior.get(key, {}).get("revision", 0)
        )
        updated = policies.next_policy(prior, key, change, registry.iso(registry.now()))
        await self.execute(
            tool_store.policies.insert().values(
                revision=rev + 1,
                actor_id=1,
                changed=key,
                rules=updated,
                created_at=registry.now(),
            )
        )
        await self.commit()

    async def change_client(self, profile_id, **values):
        table = tool_store.clients
        await self.execute(
            table.update().where(table.c.id == profile_id).values(**values)
        )
        await self.commit()

    async def events(self, who=ALICE, manage=False):
        rows = await registry.recent(self, who, manage)
        return [r for r in rows if r["source"] != "admin"]


@pytest.fixture
def workspace(monkeypatch):
    engine = sa.create_engine("sqlite+pysqlite:///:memory:")
    with engine.connect() as connection:
        tool_store.metadata.create_all(connection)
        # Only the actor row lock in throttle() needs a principal table.
        actors = sa.Table(
            Principal.__tablename__,
            sa.MetaData(),
            sa.Column("id", sa.Integer, primary_key=True),
        )
        actors.create(connection)
        connection.execute(actors.insert(), [{"id": i} for i in (1, 2, 3)])
        connection.commit()
        db = _Workspace(connection)

        async def membership(session, actor, scope):
            assert session is db
            return (actor, scope) in db.members

        monkeypatch.setattr(registry, "_resolve_effective_org_role", membership)
        monkeypatch.setattr(
            registry, "membership_covers_grant", AsyncMock(return_value=True)
        )
        monkeypatch.setattr(registry, "async_session", db.session)
        monkeypatch.setattr(public_search, "search", db.search)
        yield db
    engine.dispose()


async def _execute(who=ALICE, call_id="one", query=QUERY, revision=1):
    return await registry.execute(who, LEARN, revision, "console", call_id, query)


@pytest.mark.asyncio
async def test_workspace_actor_and_explicit_grant_must_intersect(workspace):
    db = workspace
    await db.grant()
    assert await _execute() == RESULT
    for denied in (BOB, OTHER_ORG, registry.Identity(1, 1)):
        with pytest.raises(PermissionError):
            await _execute(denied)
        with pytest.raises(PermissionError):
            await db.issue(denied)
    # An active user of another organization cannot be granted access here.
    with pytest.raises(PermissionError):
        await db.grant(users=[3], revision=1)
    assert db.search.await_count == 1
    assert len(await db.events()) == 1
    visible = await db.events(manage=True)
    assert {e["actor_id"] for e in visible} == {1, 2}
    assert {e["scope_id"] for e in visible} == {10}
    assert all(not t["user_ids"] for t in await registry.available(db, BOB))


@pytest.mark.asyncio
async def test_external_list_is_pinned_to_client_revision_and_tool(workspace):
    db = workspace
    await db.grant()
    await db.grant(slug=AWS, external=False)
    with pytest.raises(PermissionError):
        await db.issue(slugs=(LEARN, AWS))
    profile, token = await db.issue()
    visible = await registry.external_tools(profile, token)
    assert [t["slug"] for t in visible] == [LEARN]
    assert set(visible[0]) == {"slug", "tool", "name", "revision"}
    with pytest.raises(PermissionError):
        await registry.external_call(profile, token, AWS, QUERY, "unpublished")
    await db.grant(revision=1, enabled=False)
    await db.grant(revision=2)
    assert await registry.external_tools(profile, token) == []
    with pytest.raises(PermissionError):
        await registry.external_call(profile, token, LEARN, QUERY, "stale")
    with pytest.raises(RuntimeError, match="stale_revision"):
        await db.grant(revision=1)
    with pytest.raises(PermissionError):
        await _execute(revision=1)
    db.search.assert_not_awaited()


@pytest.mark.asyncio
async def test_client_and_actor_binding_is_not_transferable(workspace):
    db = workspace
    await db.grant(users=[1, 2])
    profile, token = await db.issue()
    other_profile, other_token = await db.issue(BOB)
    for pid, secret in (
        (profile, other_token),
        (other_profile, token),
        (profile, "platform-key"),
    ):
        with pytest.raises(PermissionError):
            await registry.external_tools(pid, secret)
    wrong_actor = registry.Identity(10, 2, profile)
    with pytest.raises(PermissionError):
        await registry.authorize(db, wrong_actor, LEARN, 1, token)
    table = tool_store.clients
    row = (await db.execute(sa.select(table).where(table.c.id == profile))).one()
    assert token not in repr(row)
    assert row.digest == registry.fingerprint(token)
    assert "digest" not in registry.public_client(row)
    assert token not in repr(await registry.recent(db, ALICE, True))
    assert await registry.external_call(profile, token, LEARN, QUERY, "one") == RESULT
    db.search.assert_awaited_once_with(LEARN, QUERY)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["revoked", "expired", "membership", "disabled_actor", "deleted_org"]
)
async def test_credential_or_membership_loss_denies_list_and_call(workspace, change):
    db = workspace
    await db.grant()
    profile, token = await db.issue()
    if change == "revoked":
        await db.change_client(profile, revoked=True)
    elif change == "expired":
        await db.change_client(profile, expires_at=registry.now() - timedelta(days=1))
    elif change == "membership":
        db.members.remove((1, 10))
    elif change == "disabled_actor":
        db.people[1].is_active = False
    else:
        db.people[10].deleted_at = registry.now()
    with pytest.raises(PermissionError):
        await registry.external_tools(profile, token)
    with pytest.raises(PermissionError):
        await registry.external_call(profile, token, LEARN, QUERY, "one")
    db.search.assert_not_awaited()


@pytest.mark.asyncio
async def test_revoke_after_reservation_prevents_dispatch(workspace, monkeypatch):
    db = workspace
    await db.grant()
    profile, token = await db.issue()
    original = registry.reserve

    async def reserve_then_revoke(*args, **kwargs):
        reserved = await original(*args, **kwargs)
        await db.change_client(profile, revoked=True)
        return reserved

    monkeypatch.setattr(registry, "reserve", reserve_then_revoke)
    with pytest.raises(PermissionError):
        await registry.external_call(profile, token, LEARN, QUERY, "one")
    db.search.assert_not_awaited()
    assert (await db.events())[0]["status"] == "denied"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["revoked", "access", "policy"])
async def test_recheck_before_delivery_drops_result(workspace, change):
    db = workspace
    await db.grant()
    profile, token = await db.issue()

    async def change_during_request(slug, query):
        if change == "revoked":
            await db.change_client(profile, revoked=True)
        elif change == "access":
            await db.grant(revision=1, external=False)
        else:
            await db.policy("mcp_tool_block", {"words": ["MICROSOFT_DOCS_SEARCH"]})
        return RESULT

    db.search.side_effect = change_during_request
    with pytest.raises(PermissionError):
        await registry.external_call(profile, token, LEARN, QUERY, "one")
    record = (await db.events())[0]
    assert record["status"] == "denied"
    assert record["reason"] == "authorization_changed"
    assert not any(value in repr(record) for value in (QUERY, RESULT, token))


@pytest.mark.asyncio
async def test_tool_policy_applies_to_private_and_published_access(workspace):
    db = workspace
    await db.grant()
    profile, token = await db.issue()
    await db.policy("mcp_tool_block", {"words": [LEARN.upper()]})
    assert await registry.external_tools(profile, token) == []
    with pytest.raises(PermissionError):
        await _execute()
    with pytest.raises(PermissionError):
        await registry.external_call(profile, token, LEARN, QUERY, "one")
    with pytest.raises(PermissionError):
        await db.issue()
    db.search.assert_not_awaited()


@pytest.mark.asyncio
async def test_input_rejection_result_masking_and_byte_limit(workspace):
    db = workspace
    await db.grant()
    await db.policy("input_limit", {"characters": 20})
    await db.policy("keyword_block", {"words": ["private"]})
    for i, query in enumerate(
        ("PRIVATE", "a" * 21, "https://example.org", "tfm_example", "10.0.0.1")
    ):
        with pytest.raises(ValueError):
            await _execute(call_id=f"blocked-{i}", query=query)
    db.search.assert_not_awaited()
    await db.policy("pii_mask", {"email": True, "phone": True})
    db.search.return_value = "Contact test@example.org"
    assert await _execute() == "Contact [EMAIL]"
    await db.policy("mcp_result_limit", {"kilobytes": 1})
    db.search.return_value = "汉" * 400
    with pytest.raises(ValueError, match="result_limit"):
        await _execute(call_id="large")
    db.search.return_value = "Private message"
    with pytest.raises(ValueError, match="keyword_block"):
        await _execute(call_id="redacted")
    assert "test@example.org" not in repr(await db.events())


@pytest.mark.asyncio
async def test_no_replay_after_timeout_and_cross_client_independence(workspace):
    db = workspace
    await db.grant()
    profile, token = await db.issue()
    db.search.side_effect = asyncio.TimeoutError
    with pytest.raises(ValueError, match="upstream_timeout"):
        await _execute()
    assert (await db.events())[0]["status"] == "unknown"
    db.search.side_effect = None
    with pytest.raises(ValueError, match="duplicate_call"):
        await _execute()
    assert await registry.external_call(profile, token, LEARN, QUERY, "one") == RESULT
    assert db.search.await_count == 2


@pytest.mark.asyncio
async def test_pending_budget_shared_by_clients_but_not_other_actors(workspace):
    db = workspace
    await db.grant(users=[1, 2])
    profile, token = await db.issue()
    for call_id in ("one", "two"):
        await registry.reserve(ALICE, LEARN, 1, "", "console", call_id, QUERY)
    with pytest.raises(ValueError, match="rate_limited"):
        await registry.external_call(profile, token, LEARN, QUERY, "three")
    assert await _execute(BOB) == RESULT
    db.search.assert_awaited_once()


@pytest.mark.parametrize(
    "endpoint,field,token_key",
    [
        ("responses", "input", "max_output_tokens"),
        ("messages", "system", "max_tokens"),
        ("completions", "prompt", "max_tokens"),
        ("chat/completions", "messages", "max_completion_tokens"),
    ],
)
def test_inference_policy_preserves_models_definitions_and_lower_limits(
    endpoint, field, token_key
):
    policy = {
        "pii_mask": {"enabled": True, "config": {"email": True, "phone": True}},
        "temperature": {"enabled": True, "config": {"maximum": 0.4}},
        "output_limit": {"enabled": True, "config": {"tokens": 32}},
    }
    body = {
        "model": "model@example.org",
        field: (
            [{"content": [{"type": "text", "text": "text@example.org"}]}]
            if field in {"messages", "input"}
            else "text@example.org"
        ),
        "tools": [{"name": "lookup", "description": "doc@example.org"}],
        "temperature": 1.0,
        token_key: 128,
    }
    assert policies.apply_inference(policy, endpoint, body) is None
    assert "[EMAIL]" in str(body[field])
    assert "text@example.org" not in str(body[field])
    assert body["model"] == "model@example.org"
    assert body["tools"][0]["description"] == "doc@example.org"
    assert body["temperature"] == 0.4 and body[token_key] == 32
    body[token_key] = 2
    body["temperature"] = 0.0
    assert policies.apply_inference(policy, endpoint, body) is None
    assert body[token_key] == 2 and body["temperature"] == 0.0


def test_preview_and_execution_use_same_order_and_reject_stale_edits():
    policy = {
        "input_limit": {"enabled": True, "config": {"characters": 4}},
        "keyword_block": {"enabled": True, "config": {"words": ["deny"]}},
        "mcp_read_only": {"enabled": True, "config": {}},
    }
    sample = SimpleNamespace(text="deny this", max_tokens=10, temperature=1.0)
    assert policies.preview(policy, sample)["blocked"] == "input_limit"
    with pytest.raises(ValueError, match="input_limit"):
        policies.apply_tool_text(policy, sample.text)
    sample.text = "DENY"
    assert policies.preview(policy, sample)["blocked"] == "keyword_block"
    with pytest.raises(ValueError, match="keyword_block"):
        policies.apply_tool_text(policy, sample.text)
    reason = policies.tool_denied(policy, {"name": "write", "readOnly": False})
    assert reason == "mcp_read_only"
    change = policies.PluginUpdate(enabled=True, config={"tokens": 8}, revision=0)
    updated = policies.next_policy(policy, "output_limit", change, "now")
    assert "output_limit" not in policy
    with pytest.raises(policies.ConflictException):
        policies.next_policy(updated, "output_limit", change, "later")


@pytest.mark.asyncio
async def test_new_membership_does_not_restore_an_old_grant(workspace, monkeypatch):
    await workspace.grant()
    profile, token = await workspace.issue()
    monkeypatch.setattr(
        registry, "membership_covers_grant", AsyncMock(return_value=False)
    )
    assert not (await registry.available(workspace, ALICE))[0]["allowed"]
    assert not await registry.external_tools(profile, token)
    with pytest.raises(PermissionError):
        await _execute()
    workspace.search.assert_not_awaited()


def test_catalog_network_and_adapter_contract():
    from tokenflash.gateway.service_catalog import CATALOG, PILOTS

    assert len(CATALOG) == len({i["slug"] for i in CATALOG}) == 50
    offline = [i for i in CATALOG if i["network"] == "offline"]
    assert len(offline) == 6
    for row in CATALOG:
        if row["network"] == "offline":
            assert row["endpoint"] == "builtin://" + row["slug"]
            assert row["slug"] in PILOTS and row["example"]
            assert row["auth"] == "none"
        else:
            assert row["network"] == "online"
            assert row["source"].startswith("https://")
            assert row["endpoint"].startswith("https://")
            assert "?" not in row["endpoint"] and "@" not in row["endpoint"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "slug,expected",
    [
        ("production-oee", "84.645"),
        ("inventory-days", "15"),
        ("quality-ppm", "300"),
        ("growth-rate", "24%"),
        ("series-summary", "23.2"),
        ("nvidia-guides", "NIM"),
    ],
)
async def test_offline_tools_keep_auth_without_egress(workspace, slug, expected):
    db = workspace
    query = registry.PILOTS[slug]["example"]
    await db.grant(slug=slug)
    for source in ("console", "assistant", "playground"):
        assert expected in await registry.execute(
            ALICE, slug, 1, source, "local-" + source, query
        )
    with pytest.raises(PermissionError):
        await registry.execute(OTHER_ORG, slug, 1, "console", "other", query)
    profile, token = await db.issue(slugs=(slug,))
    assert expected in await registry.external_call(
        profile, token, slug, query, "local-client"
    )
    await db.grant(slug=slug, enabled=False, revision=1)
    with pytest.raises(PermissionError):
        await registry.external_call(profile, token, slug, query, "revoked")
    db.search.assert_not_awaited()


@pytest.mark.asyncio
async def test_local_quantities_are_never_forwarded_to_search(workspace):
    db = workspace
    await db.grant(slug="quality-ppm")
    await db.grant()
    quantity = "3，10000000"
    result = await registry.execute(
        ALICE, "quality-ppm", 1, "console", "long", quantity
    )
    assert "0.3 PPM" in result
    with pytest.raises(ValueError, match="invalid_parameters"):
        await registry.execute(
            ALICE, "quality-ppm", 1, "console", "bad", "AZURE secret"
        )
    for attempt, query in enumerate(
        (quantity, "private.example.org", "AKIA" + "A" * 16)
    ):
        with pytest.raises(ValueError, match="public_query_required"):
            await _execute(query=query, call_id=f"online-{attempt}")
    await db.policy("keyword_block", {"words": ["10000000"]})
    with pytest.raises(ValueError, match="keyword_block"):
        await registry.execute(ALICE, "quality-ppm", 1, "console", "blocked", quantity)
    db.search.assert_not_awaited()
