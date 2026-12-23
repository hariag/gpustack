from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
import sys
from pathlib import Path
from threading import Barrier

import httpx

facts = json.loads(Path("/state/facts.json").read_text())
org = facts["consumer"]
users = facts["users"]
a_name, b_name = "native-consumer-owner", "native-consuming-member"
a, b = users[a_name], users[b_name]
scope = {"X-Organization-Id": str(org)}
path = f"/v2/organizations/{org}/members"


@contextmanager
def client(name):
    with httpx.Client(
        base_url="http://127.0.0.1:55659", trust_env=False, timeout=20
    ) as c:
        env = "GPUSTACK_BOOTSTRAP_PASSWORD" if name == "admin" else "G4_USERS_PASSWORD"
        assert (
            c.post(
                "/auth/login", data={"username": name, "password": os.environ[env]}
            ).status_code
            == 200
        )
        yield c


if "--after-restart" in sys.argv:
    from time import sleep

    for _ in range(160):
        try:
            with httpx.Client(
                base_url="http://127.0.0.1:55659", trust_env=False, timeout=2
            ) as c:
                if c.get("/v2/users/me").status_code in (200, 401, 403):
                    break
        except httpx.HTTPError:
            pass
        sleep(0.4)
    group_id = int(Path("/state/group.id").read_text())
    with client("admin") as admin, client(b_name) as former:
        r = admin.get(f"/v2/groups/{group_id}")
        assert r.status_code == 200 and r.json()["member_count"] == 0
        r = admin.get(path, headers=scope)
        assert r.status_code == 200 and {
            x["principal_id"] for x in r.json() if x["role"] == "owner"
        } == {a, group_id}
        assert former.get(path, headers=scope).status_code == 403
    print(
        "G9_GROUP_SERVER_RESTART same_pg=yes effective_direct_owner=yes empty_group_stays_unlinked=yes stale_scope_denied=403"
    )
    raise SystemExit(0)

with client("admin") as admin, client(a_name) as owner, client(b_name) as member:

    def call(c, method, url, expected=(200, 201), **kw):
        r = c.request(method, url, **kw)
        assert r.status_code in expected, (method, url, r.status_code)
        if r.content:
            return r.json()

    group = call(admin, "POST", "/v2/groups", json={"name": "owner-guard-check"})["id"]
    g = f"/v2/groups/{group}/members"
    call(admin, "POST", g, json={"user_ids": [b]})
    call(
        admin,
        "POST",
        path,
        headers=scope,
        json={"principal_ids": [group], "role": "owner"},
    )
    for _ in range(4):
        barrier = Barrier(2)

        def edit(c, method, url, *, barrier=barrier, **kw):
            barrier.wait(timeout=6)
            return c.request(method, url, **kw).status_code

        with ThreadPoolExecutor(max_workers=2) as threads:
            direct = threads.submit(
                edit,
                owner,
                "PUT",
                f"{path}/{a}",
                headers=scope,
                json={"role": "member"},
            )
            group_edit = threads.submit(edit, admin, "DELETE", f"{g}/{b}")
            dstatus, gstatus = direct.result(), group_edit.result()
            assert sorted([dstatus, gstatus]) == [200, 409], (dstatus, gstatus)
        assert call(admin, "GET", f"/v2/groups/{group}")["member_count"] in (0, 1)
        if dstatus == 200:
            assert call(admin, "GET", f"/v2/groups/{group}")["member_count"] == 1
            call(admin, "PUT", f"{path}/{a}", headers=scope, json={"role": "owner"})
        if gstatus == 200:
            assert call(admin, "GET", f"/v2/groups/{group}")["member_count"] == 0
            call(admin, "POST", g, json={"user_ids": [b]})
    call(admin, "DELETE", f"{path}/{b}", headers=scope)
    key = call(
        member,
        "POST",
        "/v2/api-keys",
        headers=scope,
        json={"name": "synthetic-group-key"},
    )
    key_id = key["id"]
    del key
    call(admin, "DELETE", f"{g}/{b}", (409,))
    assert call(admin, "GET", f"/v2/groups/{group}")["member_count"] == 1
    call(owner, "DELETE", f"/v2/api-keys/{key_id}", headers=scope)
    call(admin, "DELETE", f"{g}/{b}")
    call(member, "GET", path, (403,), headers=scope)
    Path("/state/group.id").write_text(str(group))
    print(
        "G9_GROUP_PG_HTTP direct-vs-group-owner=4x_[200,409] rollback-link-preserved=yes last-path-key-blocks=409 explicit-revoke-and-unlink=200 existing-session-denied=403"
    )
