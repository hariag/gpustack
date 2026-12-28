from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
from threading import Barrier

import httpx

facts = json.loads(Path("/state/facts.json").read_text())
org = facts["consumer"]
users = facts["users"]
owner_name = "native-consumer-owner"
member_name = "native-consuming-member"
owner_id, member_id = users[owner_name], users[member_name]
scope = {"X-Organization-Id": str(org)}
path = f"/v2/organizations/{org}/members"


@contextmanager
def client(name):
    c = httpx.Client(base_url="http://127.0.0.1:55659", trust_env=False, timeout=15)
    env = "GPUSTACK_BOOTSTRAP_PASSWORD" if name == "admin" else "G4_USERS_PASSWORD"
    assert (
        c.post(
            "/auth/login", data={"username": name, "password": os.environ[env]}
        ).status_code
        == 200
    )
    try:
        yield c
    finally:
        c.close()


with (
    client("admin") as admin,
    client(owner_name) as old_owner,
    client(member_name) as old_member,
):
    assert (
        old_owner.put(
            f"{path}/{member_id}", headers=scope, json={"role": "owner"}
        ).status_code
        == 200
    )
    for _ in range(6):
        barrier = Barrier(2)

        def self_change(c, pid, remove, *, barrier=barrier):
            barrier.wait(timeout=8)
            url = f"{path}/{pid}"
            if remove:
                return c.delete(url, headers=scope).status_code
            return c.put(url, headers=scope, json={"role": "member"}).status_code

        with ThreadPoolExecutor(max_workers=2) as threads:
            a = threads.submit(self_change, old_owner, owner_id, False)
            b = threads.submit(self_change, old_member, member_id, True)
            assert sorted([a.result(), b.result()]) == [200, 409]
        roster = admin.get(path, headers=scope).json()
        assert sum(x["role"] == "owner" for x in roster) == 1
        existing = {x["principal_id"]: x["role"] for x in roster}
        for pid in (owner_id, member_id):
            if pid not in existing:
                assert admin.post(
                    path, headers=scope, json={"principal_ids": [pid], "role": "owner"}
                ).status_code in (200, 201)
            elif existing[pid] != "owner":
                assert (
                    admin.put(
                        f"{path}/{pid}", headers=scope, json={"role": "owner"}
                    ).status_code
                    == 200
                )
    assert (
        old_member.put(
            f"{path}/{member_id}", headers=scope, json={"role": "member"}
        ).status_code
        == 200
    )
    assert (
        old_member.put(
            f"{path}/{member_id}", headers=scope, json={"role": "owner"}
        ).status_code
        == 403
    )
    print(
        "G9_OWNER_PG_HTTP concurrent_self_delete_and_demote=6x_[200,409] "
        "exact_one_active_owner=yes promoted_member=yes "
        "stale_demoted_actor_denied=yes"
    )
