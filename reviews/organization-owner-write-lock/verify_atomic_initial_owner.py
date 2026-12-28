from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier
from time import sleep

import httpx

facts = json.loads(Path("/state/facts.json").read_text())
path = "/v2/organization-initialization"
admin_password = os.environ["GPUSTACK_BOOTSTRAP_PASSWORD"]
password = os.environ["G4_USERS_PASSWORD"]
former_owner = "native-consumer-owner"
org = facts["consumer"]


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
def client(name=None):
    with httpx.Client(
        base_url="http://127.0.0.1:55659", trust_env=False, timeout=22
    ) as c:
        if name:
            for _ in range(150):
                try:
                    r = c.post(
                        "/auth/login",
                        data={
                            "username": name,
                            "password": admin_password if name == "admin" else password,
                        },
                    )
                    assert r.status_code == 200, (name, r.status_code)
                    break
                except httpx.ConnectError:
                    sleep(0.4)
            else:
                raise RuntimeError("stock Server failed to become ready")
        yield c


def call(c, method, url, good, **kw):
    r = c.request(method, url, **kw)
    assert r.status_code in good, (method, url, r.status_code)
    return r


def count_org(name):
    # Names supplied exclusively by fixed synthetic fixture assertions.
    assert all(x.islower() or x == "-" for x in name)
    return sql(f"SELECT count(*) FROM principals WHERE kind='ORG' AND name='{name}'")


if "--default-off" in sys.argv:
    with client("admin") as admin:
        call(admin, "GET", f"{path}/candidates", (404,))
        call(
            admin,
            "POST",
            path,
            (404,),
            json={
                "name": "blocked-default",
                "initial_owner_id": facts["users"][former_owner],
            },
        )
        created = call(
            admin,
            "POST",
            "/v2/organizations",
            (200, 201),
            json={"name": "legacy-keeps-semantics"},
        ).json()
        listed = call(
            admin, "GET", f'/v2/organizations/{created["id"]}/members', (200,)
        ).json()
        assert listed == [] and count_org("blocked-default") == "0"
        print(
            "G9_ATOMIC_DEFAULT_OFF route_unmounted=yes "
            "legacy_org_without_membership_unchanged=yes"
        )
    raise SystemExit(0)


with (
    client("admin") as admin,
    client(former_owner) as org_owner,
    client("native-consuming-member") as member,
):

    def make_user(username, **kw):
        return call(
            admin, "POST", "/v2/users", (200, 201), json={"username": username, **kw}
        ).json()["id"]

    local = make_user("synthetic-bootstrap-local", password=password)
    inactive = make_user(
        "synthetic-bootstrap-inactive", password=password, is_active=False
    )
    sso = make_user("synthetic-bootstrap-idp", source="OIDC")
    assert count_org("atomic-good") == "0"
    with client() as anonymous:
        call(anonymous, "GET", f"{path}/candidates", (401, 403))
    for actor in (org_owner, member):
        scoped = {"X-Organization-Id": str(org)}
        call(actor, "GET", f"{path}/candidates", (403,), headers=scoped)
        call(
            actor,
            "POST",
            path,
            (403,),
            headers=scoped,
            json={"name": "unprivileged", "initial_owner_id": local},
        )
    page = call(
        admin,
        "GET",
        f"{path}/candidates",
        (200,),
        params={"q": "synthetic-bootstrap", "limit": 2},
    ).json()
    assert page["items"] == [{"id": local, "label": "synthetic-bootstrap-local"}]
    assert (
        page["policy"] == "active-local-human-password-ready-v1"
        and page["after"] is None
    )
    p1 = call(admin, "GET", f"{path}/candidates", (200,), params={"limit": 1}).json()
    p2 = call(
        admin,
        "GET",
        f"{path}/candidates",
        (200,),
        params={"limit": 1, "after": p1["after"]},
    ).json()
    assert p1["items"][0]["id"] < p2["items"][0]["id"]
    for i in (inactive, sso, org, local + 999):
        call(
            admin,
            "POST",
            path,
            (409,),
            json={"name": "bad-eligibility", "initial_owner_id": i},
        )
    assert count_org("bad-eligibility") == "0"
    call(
        admin, "POST", path, (422,), json={"name": "bad-type", "initial_owner_id": True}
    )
    call(
        admin,
        "POST",
        path,
        (422,),
        json={"name": "bad-type", "initial_owner_id": local, "role": "member"},
    )
    call(
        admin,
        "POST",
        path,
        (400, 422),
        json={"name": "personal", "initial_owner_id": local},
    )
    sql(
        "ALTER TABLE principal_memberships ADD CONSTRAINT "
        f"fixture_abort_owner_link CHECK (member_principal_id <> {int(local)})"
    )
    failed = call(
        admin,
        "POST",
        path,
        (500,),
        json={"name": "injected-rollback", "initial_owner_id": local},
    )
    assert (
        "fixture_abort_owner_link" not in failed.text
        and "principal_memberships" not in failed.text
    )
    assert count_org("injected-rollback") == "0"
    assert (
        sql(
            "SELECT count(*) FROM principal_memberships WHERE "
            f"member_principal_id={int(local)}"
        )
        == "0"
    )
    sql("ALTER TABLE principal_memberships DROP CONSTRAINT fixture_abort_owner_link")

    with client("admin") as other, ThreadPoolExecutor(max_workers=2) as pool:
        start = Barrier(2)

        def create(c, name, candidate):
            start.wait(timeout=7)
            return c.post(path, json={"name": name, "initial_owner_id": candidate})

        responses = [
            pool.submit(create, c, "atomic-good", local) for c in (admin, other)
        ]
        values = [r.result() for r in responses]
        assert sorted(r.status_code for r in values) == [201, 409]
        chosen = next(r.json() for r in values if r.status_code == 201)
        new_org = chosen["organization"]["id"]
        assert (
            chosen["initial_owner"]
            == {"id": local, "label": "synthetic-bootstrap-local"}
            and chosen["role"] == "owner"
        )
        assert count_org("atomic-good") == "1"
        assert (
            sql(
                "SELECT count(*) FROM principal_memberships WHERE "
                f"parent_principal_id={int(new_org)} AND "
                f"member_principal_id={int(local)} AND role='OWNER'"
            )
            == "1"
        )
        with client("synthetic-bootstrap-local") as fresh:
            me = call(fresh, "GET", "/v2/users/me/organizations", (200,)).json()
            assert any(
                m["organization"]["id"] == new_org and m["role"] == "owner" for m in me
            )
        race_user = make_user("synthetic-bootstrap-race", password=password)
        start = Barrier(2)

        def deactivate():
            start.wait(timeout=7)
            return other.patch(
                f"/v2/users/{race_user}/activation", json={"is_active": False}
            )

        x = pool.submit(create, admin, "atomic-deactivate-race", race_user)
        y = pool.submit(deactivate)
        result = x.result()
        assert y.result().status_code == 200 and result.status_code in (201, 409)
        if result.status_code == 409:
            assert count_org("atomic-deactivate-race") == "0"
        else:
            rid = int(result.json()["organization"]["id"])
            assert (
                sql(
                    "SELECT count(*) FROM org_owner_recovery_state WHERE "
                    f"organization_id={rid}"
                )
                == "1"
            )
        with client() as probe:
            call(
                probe,
                "POST",
                "/auth/login",
                (401, 403),
                data={"username": "synthetic-bootstrap-race", "password": password},
            )
    call(
        admin,
        "PATCH",
        f"/v2/users/{local}/activation",
        (200,),
        json={"is_active": False},
    )
    assert (
        sql(
            "SELECT count(*) FROM org_owner_recovery_state WHERE "
            f"organization_id={int(new_org)}"
        )
        == "1"
    )
    legacy = call(
        admin,
        "POST",
        "/v2/organizations",
        (200, 201),
        json={"name": "legacy-with-pilot-on"},
    ).json()
    assert (
        call(admin, "GET", f'/v2/organizations/{legacy["id"]}/members', (200,)).json()
        == []
    )
    print(
        "G9_ATOMIC_ON real_admin_only=yes "
        "minimally_scoped_paginated_candidates=yes "
        "inactive_idp_wrong_kind_refused=yes write_rollback_no_orphan=yes "
        "concurrent_same_name=201+409 fresh_owner_login=yes "
        "deactivation_serialization_and_no_access=yes legacy_not_fallback=yes"
    )
