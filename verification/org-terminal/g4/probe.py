"""Normal HTTP user/organization lifecycle and audit reader, isolated only."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import os
import sys
import time
import httpx


def client():
    return httpx.Client(base_url="http://127.0.0.1:55659", trust_env=False, timeout=15)


def req(c, method, path, ok, **kw):
    r = c.request(method, path, **kw)
    assert r.status_code in ok, (method, path, r.status_code, r.text[:250])
    return r


def login(c, u, p):
    req(c, "POST", "/auth/login", {200}, data={"username": u, "password": p})
    return req(c, "GET", "/v2/users/me", {200}).json()["id"]


def scoped(i):
    return {"X-Organization-Id": str(i)}


def seed(admin):
    users = {}
    for u in (
        "native-consumer-owner",
        "native-producer-owner",
        "native-consuming-member",
    ):
        users[u] = req(
            admin,
            "POST",
            "/v2/users",
            {200, 201},
            json={"username": u, "password": os.environ["G4_USERS_PASSWORD"]},
        ).json()["id"]
    orgs = {}
    for name in ("native-consumer", "native-producer"):
        orgs[name] = req(
            admin,
            "POST",
            "/v2/organizations",
            {200, 201},
            json={"name": name, "display_name": name},
        ).json()["id"]
        req(
            admin,
            "POST",
            f"/v2/organizations/{orgs[name]}/members",
            {200, 201},
            json={"role": "owner", "principal_ids": [users[name + "-owner"]]},
        )
    consumer = orgs["native-consumer"]
    producer = orgs["native-producer"]
    req(
        admin,
        "POST",
        f"/v2/organizations/{consumer}/members",
        {200, 201},
        json={"role": "member", "principal_ids": [users["native-consuming-member"]]},
    )
    rid = req(
        admin,
        "POST",
        "/v2/model-routes",
        {200, 201},
        headers=scoped(producer),
        json={"name": "receipt-audit", "categories": ["llm"]},
    ).json()["id"]
    req(
        admin,
        "POST",
        f"/v2/model-routes/{rid}/access",
        {200},
        headers=scoped(producer),
        json={
            "principals": [
                {"principal_id": consumer, "principal_type": "org"},
                {"principal_id": producer, "principal_type": "org"},
            ]
        },
    )
    return dict(users=users, consumer=consumer, producer=producer, route=rid)


def audit(admin, consumer_owner, producer_owner, member, expected):
    a, b = expected["consumer"], expected["producer"]
    users = expected["users"]
    for c, u in [
        (consumer_owner, "native-consumer-owner"),
        (producer_owner, "native-producer-owner"),
        (member, "native-consuming-member"),
    ]:
        assert login(c, u, os.environ["G4_USERS_PASSWORD"]) == users[u]
    dt = datetime.now(timezone.utc).date()
    query = dict(
        start_date=(dt - timedelta(days=1)).isoformat(),
        end_date=(dt + timedelta(days=1)).isoformat(),
        scope="all",
    )

    def reader(c, i, ok=None):
        if ok is None:
            ok = {200}
        return req(c, "GET", "/v2/usage/details", ok, params=query, headers=scoped(i))

    mine = reader(consumer_owner, a).json()
    assert len(mine["items"]) == mine["pagination"]["total"] == 1, mine
    row = mine["items"][0]
    assert row["id"] == expected["detail_id"], row
    assert (
        row["request_id"] == expected["request_id"]
        and row["upstream_response_id"] == expected["upstream_id"]
    ), row
    assert (
        row["input_tokens"] == expected["prompt_tokens"]
        and row["output_tokens"] == expected["completion_tokens"]
    ), row
    assert row["organization"]["id"] == a, row
    assert reader(producer_owner, b).json()["pagination"]["total"] == 0
    reader(consumer_owner, b, {403, 404})
    reader(producer_owner, a, {403, 404})
    reader(member, a, {403, 404})
    req(
        admin,
        "DELETE",
        f"/v2/organizations/{a}/members/{users['native-consuming-member']}",
        {200, 204},
    )
    reader(member, a, {403, 404})
    assert reader(consumer_owner, a).json()["items"][0]["id"] == expected["detail_id"]
    print(
        "REAL_NATIVE_USAGE_AUDIT_HTTP exactly_one=yes cross_org_denied=yes member_denied=yes revoked_history_retained=yes",
        flush=True,
    )


with client() as admin, client() as co, client() as po, client() as member:
    for _ in range(100):
        try:
            if admin.get("/").status_code == 200:
                break
        except httpx.ConnectError:
            pass
        p = Path("/proc/" + os.environ["PAIR_API_PID"])
        assert p.exists()
        time.sleep(1)
    else:
        raise AssertionError("app not ready")
    login(admin, "admin", os.environ["TOKENFLASH_BOOTSTRAP_PASSWORD"])
    if sys.argv[1] == "seed":
        Path("/state/facts.json").write_text(json.dumps(seed(admin)))
    else:
        audit(
            admin, co, po, member, json.loads(Path("/state/expected.json").read_text())
        )
