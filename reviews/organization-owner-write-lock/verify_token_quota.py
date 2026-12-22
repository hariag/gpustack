from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
import asyncio
import json
import os
import sys
from time import sleep
from pathlib import Path
from threading import Barrier

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from gpustack.server.organization_quota import (
    QuotaKind,
    QuotaOutcome,
    QuotaRequest,
    reconcile_organization_quota,
    reserve_organization_quota,
)

facts = json.loads(Path("/state/facts.json").read_text())
a, b = facts["consumer"], facts["producer"]
url = "/v2/organization-token-quotas"
day = int(datetime.now(timezone.utc).timestamp()) // 86400


@contextmanager
def client(user):
    with httpx.Client(
        base_url="http://127.0.0.1:55659", trust_env=False, timeout=15
    ) as c:
        env = "GPUSTACK_BOOTSTRAP_PASSWORD" if user == "admin" else "G4_USERS_PASSWORD"
        for _ in range(150):
            try:
                r = c.post(
                    "/auth/login", data={"username": user, "password": os.environ[env]}
                )
                assert r.is_success, (user, r.status_code)
                break
            except httpx.ConnectError:
                sleep(0.4)
        else:
            raise RuntimeError("Stock Server did not become ready")
        yield c


def call(c, method, org, expected=(200,), *, scope=None, **kw):
    r = c.request(
        method,
        f"{url}/{org}",
        headers={} if scope is None else {"X-Organization-Id": str(scope)},
        **kw,
    )
    assert r.status_code in expected, (method, org, r.status_code)
    return r.json() if r.content else None


async def ledgers(do):
    engine = create_async_engine(
        "postgresql+asyncpg://qa_local@127.0.0.1:55432/pair_cli"
    )
    open_session = async_sessionmaker(engine)

    async def reserve(org, key, units):
        q = QuotaRequest(org, QuotaKind.TOKEN, day, key, units)
        async with open_session.begin() as s:
            return await reserve_organization_quota(s, q)

    try:
        if do == "consume":
            statuses = await asyncio.gather(
                reserve(a, "a-attempt-one", 20),
                reserve(a, "a-attempt-two", 20),
                reserve(b, "b-attempt-one", 18),
                reserve(b, "b-attempt-two", 18),
            )
            assert statuses[:2].count(QuotaOutcome.RESERVED) == 1
            assert statuses[:2].count(QuotaOutcome.EXHAUSTED) == 1
            assert statuses[2:].count(QuotaOutcome.RESERVED) == 1
            assert statuses[2:].count(QuotaOutcome.EXHAUSTED) == 1
            winner = QuotaRequest(
                a,
                QuotaKind.TOKEN,
                day,
                (
                    "a-attempt-one"
                    if statuses[0] == QuotaOutcome.RESERVED
                    else "a-attempt-two"
                ),
                20,
            )
            async with open_session.begin() as s:
                assert (
                    await reconcile_organization_quota(s, winner, verified_units=17)
                    == QuotaOutcome.RECONCILED
                )
            assert await reserve(b, "b-held-second", 10) == QuotaOutcome.RESERVED
        elif do == "after":
            assert await reserve(a, "a-no-rewrite", 1) == QuotaOutcome.EXHAUSTED
            assert await reserve(b, "b-no-rewrite", 1) == QuotaOutcome.EXHAUSTED
            async with open_session() as s:
                assert (
                    await s.execute(text("SELECT version_num FROM alembic_version"))
                ).scalar_one() == "ae860f3912f1"
                result = await s.execute(
                    text(
                        "SELECT org_id, charged_units FROM org_quota_counter ORDER BY org_id"
                    )
                )
                assert result.all() == [(a, 17), (b, 28)]
        else:
            raise AssertionError(do)
    finally:
        await engine.dispose()


if "--default-off" in sys.argv:
    with client("admin") as admin:
        call(admin, "GET", a, (404,))
        call(admin, "PUT", a, (404,), json={"expected_revision": 0, "daily_limit": 30})
        assert admin.get("/v2/users/me").status_code == 200
        print(
            "G9_TOKEN_POLICY_DEFAULT_OFF routes_unmounted=yes ordinary_auth_preserved=yes"
        )
    raise SystemExit(0)

if "--after" in sys.argv:
    with client("admin") as admin, client("native-consumer-owner") as revoked:
        row = call(admin, "GET", a)
        assert (
            row["revision"],
            row["daily_limit"],
            row["settled_tokens"],
            row["open_hold_tokens"],
        ) == (2, 10, 17, 0)
        row = call(admin, "GET", b)
        assert (
            row["revision"],
            row["daily_limit"],
            row["settled_tokens"],
            row["open_hold_tokens"],
        ) == (2, 25, 0, 28)
        call(revoked, "GET", a, (403,), scope=a)
        asyncio.run(ledgers("after"))
        print(
            "G9_TOKEN_POLICY_RESTART "
            "both_revisions_caps_and_ledgers_durable=yes "
            "revoked_owner_still_denied=yes"
        )
    raise SystemExit(0)


with (
    client("admin") as admin,
    client("native-consumer-owner") as owner,
    client("native-consuming-member") as member,
    client("native-producer-owner") as producer,
):
    unconfigured = call(admin, "GET", a)
    assert unconfigured["revision"] == 0 and unconfigured["daily_limit"] is None
    call(member, "GET", a, (403,), scope=a)
    call(owner, "GET", b, (403,), scope=a)
    call(admin, "GET", b, (403,), scope=a)
    call(
        owner,
        "PUT",
        a,
        (403,),
        scope=a,
        json={"expected_revision": 0, "daily_limit": 100},
    )
    call(admin, "PUT", a, (422,), json={"expected_revision": 0, "daily_limit": True})
    changed = call(admin, "PUT", a, json={"expected_revision": 0, "daily_limit": 30})
    assert changed["revision"] == 1 and changed["remaining_for_admission"] == 30
    call(admin, "PUT", b, json={"expected_revision": 0, "daily_limit": 30})
    asyncio.run(ledgers("consume"))

    with client("admin") as other, ThreadPoolExecutor(max_workers=2) as pool:
        barrier = Barrier(2)

        def update(c):
            barrier.wait(timeout=5)
            return c.put(
                f"{url}/{a}", json={"expected_revision": 1, "daily_limit": 10}
            ).status_code

        jobs = [pool.submit(update, c) for c in (admin, other)]
        assert sorted(x.result() for x in jobs) == [200, 409]

    assert (
        call(admin, "PUT", b, json={"expected_revision": 1, "daily_limit": 25})[
            "revision"
        ]
        == 2
    )
    again = call(owner, "GET", a, scope=a)
    assert (
        again["revision"],
        again["daily_limit"],
        again["settled_tokens"],
        again["open_hold_tokens"],
        again["remaining_for_admission"],
    ) == (2, 10, 17, 0, 0)
    again = call(producer, "GET", b, scope=b)
    assert (
        again["revision"],
        again["daily_limit"],
        again["settled_tokens"],
        again["open_hold_tokens"],
        again["remaining_for_admission"],
    ) == (2, 25, 0, 28, 0)
    asyncio.run(ledgers("after"))
    member_id = facts["users"]["native-consuming-member"]
    old_owner = facts["users"]["native-consumer-owner"]
    for target, role in ((member_id, "owner"), (old_owner, "member")):
        r = admin.put(
            f"/v2/organizations/{a}/members/{target}",
            headers={"X-Organization-Id": str(a)},
            json={"role": role},
        )
        assert r.status_code == 200, r.status_code
    call(owner, "GET", a, (403,), scope=a)
    assert call(member, "GET", a, scope=a)["revision"] == 2
    # These are synthetic allocator calls (not inference), so no usage rows or
    # gateway/Worker success is asserted here.
    print(
        "G9_TOKEN_POLICY_PG_HTTP auth_and_scope_bound=yes "
        "two_orgs_concurrent_caps=yes CAS_200_409=yes "
        "actual_allocator_reads_updated_cap=yes "
        "lowered_cap_preserves_settled_and_open_holds=yes"
    )
