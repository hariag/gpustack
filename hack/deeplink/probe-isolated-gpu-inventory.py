import json
"""Real native management API and ordinary Worker registration; no model jobs."""

import os
from pathlib import Path
from secrets import token_hex
import subprocess
from time import monotonic, sleep

import httpx


BASE = "http://127.0.0.1:55659"


def ok(response):
    assert 200 <= response.status_code < 300, (
        response.request.url.path,
        response.status_code,
    )
    return response.json() if response.content else None


def wait(check, seconds):
    end = monotonic() + seconds
    while monotonic() < end:
        try:
            result = check()
        except (httpx.TransportError, AssertionError):
            result = None
        if result:
            return result
        sleep(0.3)
    raise AssertionError("isolated service did not get ready")


def seed():
    isolate = Path("/state")
    password = (isolate / "bootstrap").read_text()
    with httpx.Client(base_url=BASE, timeout=4) as admin:
        wait(lambda: admin.get("/healthz").status_code == 200, 75)
        ok(admin.post("/auth/login", data={"username": "admin", "password": password}))
        new_password = "U2x!" + token_hex(24)
        ok(
            admin.post(
                "/auth/update-password",
                json={
                    "current_password": password,
                    "new_password": new_password,
                },
            )
        )
        ok(
            admin.post(
                "/auth/login", data={"username": "admin", "password": new_password}
            )
        )
        a = ok(
            admin.post(
                "/v2/organizations",
                json={
                    "name": "native-owner-preview",
                    "display_name": "Native owner preview",
                },
            )
        )
        b = ok(
            admin.post(
                "/v2/organizations",
                json={"name": "native-owner-other", "display_name": "Separate org"},
            )
        )
        org_id, denied_org = a["id"], b["id"]
        user_pass = "U2m!" + token_hex(24)
        user = ok(
            admin.post(
                "/v2/users",
                json={
                    "username": "owner-operator",
                    "password": user_pass,
                    "is_admin": False,
                },
            )
        )
        ok(
            admin.post(
                f"/v2/organizations/{org_id}/members",
                json={
                    "principal_ids": [user["id"]],
                    "role": "owner",
                },
            )
        )
        as_org = {"X-Organization-ID": str(org_id)}
        with httpx.Client(base_url=BASE, timeout=4) as owner:
            ok(
                owner.post(
                    "/auth/login",
                    data={"username": "owner-operator", "password": user_pass},
                )
            )
            assert (
                owner.get(
                    "/v2/clusters", headers={"X-Organization-ID": str(denied_org)}
                ).status_code
                == 403
            )
            cluster = ok(
                owner.post(
                    "/v2/clusters",
                    headers=as_org,
                    json={
                        "name": "isolated-native-owner",
                        "provider": "Docker",
                        "server_url": "http://server:55659",
                    },
                )
            )
            cid = cluster["id"]
            assert cluster["owner_principal_id"] == org_id
            credential = ok(
                owner.get(f"/v2/clusters/{cid}/registration-token", headers=as_org)
            )

            target = Path("/registration")
            (target / "worker-token").write_text(credential["token"])
            (target / "scope.json").write_text(
                json.dumps({"organization": org_id, "cluster": cid, "username": "owner-operator",
                            "password": user_pass}),
            )


def verify():
    scope = json.loads(Path("/registration/scope.json").read_text())
    headers = {"X-Organization-ID": str(scope["organization"])}
    with httpx.Client(base_url=BASE, timeout=4) as owner:
        ok(owner.post("/auth/login", data={"username":scope["username"],"password":scope["password"]}))
        def enclosure():
            data = ok(owner.get("/v2/workers", headers=headers))
            return next((row for row in data["items"] if row["name"]=="single-uuid-inventory"
                         and row["state"]=="ready" and not row["unreachable"]), None)
        row = wait(enclosure, 100)
        assert row["cluster_id"] == scope["cluster"]
        assert row["owner_principal_id"] == scope["organization"]
        devices = row["status"]["gpu_devices"]
        assert len(devices)==1 and devices[0]["vendor"].lower()=="nvidia"
        assert devices[0]["uuid"] == Path("/registration/expected-uuid").read_text().strip()
        assert not ok(owner.get("/v2/model-instances", headers=headers))["items"]
        print("REAL_STANDARD_WORKER_READY_ONE_PHYSICAL_NVIDIA_UUID_ZERO_MODEL_INSTANCES",
              flush=True)


if __name__ == "__main__":
    import sys
    {"seed": seed, "verify": verify}[sys.argv[1]]()
