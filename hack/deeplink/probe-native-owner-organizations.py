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


def run():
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
                        "server_url": BASE,
                    },
                )
            )
            cid = cluster["id"]
            assert cluster["owner_principal_id"] == org_id
            credential = ok(
                owner.get(f"/v2/clusters/{cid}/registration-token", headers=as_org)
            )
            env = {**os.environ, "GPUSTACK_TOKEN": credential["token"]}
            argv = [
                "/qa/venv/bin/python",
                "/state/install/bin/gpustack",
                "start",
                "--server-url",
                BASE,
                "--worker-name",
                "bridge-native-cpu",
                "--worker-ip",
                "127.0.0.1",
                "--worker-ifname",
                "lo",
                "--worker-port",
                "55688",
                "--proxy-mode",
                "tunnel",
                "--disable-metrics",
                "--disable-update-check",
                "--disable-tracing",
                "--data-dir",
                "/state/worker",
            ]
            with (isolate / "worker.log").open("w") as log:
                worker = subprocess.Popen(argv, env=env, stdout=log, stderr=log)
                try:

                    def ready():
                        if worker.poll() is not None:
                            raise RuntimeError("isolated normal Worker exited")
                        rows = ok(owner.get("/v2/workers", headers=as_org))["items"]
                        return next(
                            (
                                item
                                for item in rows
                                if (
                                    item["name"] == "bridge-native-cpu"
                                    and item["cluster_id"] == cid
                                    and str(item["state"]).lower() == "ready"
                                    and not item.get("unreachable")
                                )
                            ),
                            None,
                        )

                    row = wait(ready, 75)
                    assert row["owner_principal_id"] == org_id
                    assert not (row.get("status") or {}).get("gpu_devices")
                    assert (
                        owner.get(
                            f"/v2/clusters/{cid}/registration-token",
                            headers={
                                "X-Organization-ID": str(denied_org),
                            },
                        ).status_code
                        == 403
                    )
                    assert not ok(owner.get("/v2/model-instances", headers=as_org))[
                        "items"
                    ]
                    # This fresh credential belongs only to this disposable test.
                    registered_key = (isolate / "worker" / "worker_token").read_text().strip()
                    assert registered_key
                    with httpx.Client(
                        base_url=BASE, timeout=4,
                        headers={"Authorization": "Bearer " + registered_key},
                    ) as assigned_worker:
                        assert ok(assigned_worker.get(f"/v2/workers/{row['id']}"))["id"] == row["id"]
                        absent_id = 2147483300  # the isolated instance list is empty
                        assert assigned_worker.get(
                            f"/v2/model-instances/{absent_id}/pd-execution-config"
                        ).status_code == 404
                    print("REAL_ASSIGNED_WORKER_TOKEN_VALID_NO_PD_MEMBER_SAFE_404", flush=True)

                    print(
                        "REAL_ORG_MEMBER_DOCKER_CLUSTER_AND_WORKER_READY "
                        "foreign_org_denied=true gpu_devices=0 scheduled_models=0",
                        flush=True,
                    )
                finally:
                    worker.terminate()
                    try:
                        worker.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        worker.kill()
                        worker.wait(timeout=5)
            print("STANDARD_WORKER_RECLAIMED", flush=True)


if __name__ == "__main__":
    run()
