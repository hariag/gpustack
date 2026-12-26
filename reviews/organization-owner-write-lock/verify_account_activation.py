from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from time import sleep

import httpx

facts = json.loads(Path("/state/facts.json").read_text())
org = facts["consumer"]
name, member_name = "native-consumer-owner", "native-consuming-member"
owner_id, member_id = facts["users"][name], facts["users"][member_name]
scope = {"X-Organization-Id": str(org)}
roster = f"/v2/organizations/{org}/members"
activation = f"/v2/users/{owner_id}/activation"


def sql(query):
    return subprocess.check_output(
        [
            "/usr/bin/psql",
            "-h",
            "/state/pgsock",
            "-p",
            "55432",
            "-U",
            "qa_local",
            "-d",
            "pair_cli",
            "-At",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            query,
        ],
        text=True,
    ).strip()


@contextmanager
def client(user):
    with httpx.Client(
        base_url="http://127.0.0.1:55659", trust_env=False, timeout=15
    ) as c:
        if user:
            env = (
                "GPUSTACK_BOOTSTRAP_PASSWORD"
                if user == "admin"
                else "G4_USERS_PASSWORD"
            )
            r = c.post(
                "/auth/login", data={"username": user, "password": os.environ[env]}
            )
            assert r.status_code == 200, (user, r.status_code)
        yield c


def call(c, method, path, expected, **kwargs):
    r = c.request(method, path, **kwargs)
    assert r.status_code in expected, (method, path, r.status_code)
    return r


if "--after-restart" in sys.argv:
    with client(None) as probe:
        for _ in range(160):
            try:
                if probe.get("/v2/users/me").status_code in (200, 401, 403):
                    break
            except httpx.HTTPError:
                pass
            sleep(0.4)
    assert sql("SELECT count(*) FROM org_owner_recovery_state") == "1"
    assert sql("SELECT count(*) FROM org_owner_recovery_audit") == "1"
    with client(None) as probe:
        call(
            probe,
            "POST",
            "/auth/login",
            (401, 403),
            data={"username": name, "password": os.environ["G4_USERS_PASSWORD"]},
        )
    with client("admin") as admin, client(member_name) as member:
        call(
            admin,
            "PUT",
            f"{roster}/{member_id}",
            (409,),
            headers=scope,
            json={"role": "owner"},
        )
        call(member, "GET", roster, (200,), headers=scope)
    print(
        "G9_ACCOUNT_RESTART durable_single_audit=yes "
        "recovery_still_required=yes former_login_denied=yes "
        "unchanged_member_read=yes"
    )
    raise SystemExit(0)

with (
    client("admin") as admin,
    client(name) as owner,
    client(member_name) as member,
    client(None) as bearer,
):
    assert sql("SELECT version_num FROM alembic_version") == "f8a86ce22108"
    assert sql("SELECT count(*) FROM org_owner_recovery_audit") == "0"
    key = call(
        owner,
        "POST",
        "/v2/api-keys",
        (200, 201),
        headers=scope,
        json={"name": "synthetic-account-key"},
    ).json()
    key_id = key["id"]
    key_headers = {"Authorization": "Bearer " + key["value"], **scope}
    del key
    call(bearer, "GET", "/v2/users/me", (200,), headers=key_headers)
    call(member, "PATCH", activation, (401, 403), json={"is_active": False})

    sql(
        "ALTER TABLE org_owner_recovery_audit ADD CONSTRAINT synthetic_abort "
        "CHECK (cause <> 'account_deactivated')"
    )
    call(admin, "PATCH", activation, (500,), json={"is_active": False})
    assert sql("SELECT count(*) FROM org_owner_recovery_state") == "0"
    call(owner, "GET", roster, (200,), headers=scope)
    sql("ALTER TABLE org_owner_recovery_audit DROP CONSTRAINT synthetic_abort")

    start = Barrier(2)

    def deactivate(c):
        start.wait(timeout=8)
        return call(c, "PATCH", activation, (200,), json={"is_active": False}).json()

    with client("admin") as other_admin, ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(deactivate, admin)
        b = pool.submit(deactivate, other_admin)
        assert all(x.result()["is_active"] is False for x in (a, b))

    call(owner, "GET", roster, (401, 403), headers=scope)
    call(bearer, "GET", "/v2/users/me", (401, 403), headers=key_headers)
    call(member, "GET", roster, (200,), headers=scope)
    call(
        member,
        "PUT",
        f"{roster}/{member_id}",
        (403,),
        headers=scope,
        json={"role": "owner"},
    )
    call(
        admin,
        "PUT",
        f"{roster}/{member_id}",
        (409,),
        headers=scope,
        json={"role": "owner"},
    )
    unrelated = call(
        admin,
        "POST",
        "/v2/users",
        (200, 201),
        json={
            "username": "synthetic-personal-account",
            "password": os.environ["G4_USERS_PASSWORD"],
        },
    ).json()["id"]
    url = f"/v2/users/{unrelated}/activation"
    call(admin, "PATCH", url, (200,), json={"is_active": False})
    call(admin, "PATCH", url, (200,), json={"is_active": True})
    with client("synthetic-personal-account") as personal:
        call(personal, "GET", "/v2/users/me", (200,))

    assert (
        sql(
            "SELECT organization_id || '|' || episode || '|' || "
            "subject_user_id || '|' || cause FROM org_owner_recovery_audit"
        )
        == f"{org}|1|{owner_id}|account_deactivated"
    )
    assert (
        sql(
            f"SELECT count(*) FROM api_keys WHERE id={int(key_id)} AND deleted_at IS NULL"
        )
        == "1"
    )
    assert (
        sql(
            f"SELECT count(*) FROM org_owner_recovery_state WHERE organization_id={int(org)}"
        )
        == "1"
    )
    print(
        "G9_ACCOUNT_HTTP migration=yes old_session_denied=yes "
        "warm_key_denied=yes key_row_intentionally_retained=yes "
        "rollback_of_auth_and_audit=yes deduplicated_concurrent_episode=yes "
        "unrelated_personal_reactivation=yes "
        "platform_unreviewed_recovery_write=409 ordinary_member_read=yes"
    )
