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
                json.dumps({"organization": org_id, "cluster": cid, "other_org": denied_org, "username": "owner-operator",
                            "password": user_pass}),
            )


def verify():
    scope = json.loads(Path("/registration/scope.json").read_text())
    headers = {"X-Organization-ID": str(scope["organization"])}
    with httpx.Client(base_url=BASE, timeout=7) as owner:
        ok(owner.post("/auth/login", data={"username":scope["username"],"password":scope["password"]}))
        def ready():
            data = ok(owner.get("/v2/workers", headers=headers))
            return next((w for w in data["items"] if w["name"] == "scheduler-inventory-only"
                         and w["state"]=="ready" and not w["unreachable"]),None)
        row=wait(ready,100)
        assert row["cluster_id"]==scope["cluster"] and row["owner_principal_id"]==scope["organization"]
        status=row["status"]
        assert not status.get("gpu_devices")
        assert not any(v.startswith("operator-engine-evidence-v1") for v in status["pd_execution_features"])
        assert not ok(owner.get("/v2/model-instances", headers=headers))["items"]
        with httpx.Client(timeout=3,trust_env=False) as c:
            def local_health():
                try:
                    return c.get("http://worker:55688/healthz").status_code == 200
                except httpx.RequestError:
                    return False
            wait(local_health, 50)
            assert c.get("http://worker:55688/proxy/health").status_code==401
            assert c.get("http://worker:55688/proxy/health",
                         headers={"Authorization":"Bearer " + Path("/registration/worker-token").read_text()}
                         ).status_code==400
            data=c.get("http://peer:8787/health")
            assert data.status_code==200 and data.content==b"owned-cpu-http-only"
        if os.environ.get("GPUSTACK_REVIEW_CPU_ZERO_REPLICA") == "1":
            path = Path("/review-model/test-model.gguf")
            assert path.is_file() and path.stat().st_size > 1_000_000
            review = {
                "name":"cpu-review-no-execution", "cluster_id":scope["cluster"],
                "source":"local_path", "local_path":str(path.parent), "backend":"Custom",
                "image_name":"docker.1ms.run/library/python@sha256:c0f2c86bffc717a7b42cb53ff6022ff5f51f25f355ef496fca4b06b316e78fcd",
                "run_command":"/usr/local/bin/python --version",
                "replicas":0, "enable_model_route":False, "restart_on_error":False,
                "cpu_offloading":True, "distributed_inference_across_workers":False,
            }
            denied = {"X-Organization-ID":str(scope["other_org"])}
            assert owner.post("/v2/models",headers=denied,json=review).status_code in {403,404}
            model = ok(owner.post("/v2/models",headers=headers,json=review))
            mid = model["id"]
            member_url = f"/v2/models/{mid}"
            try:
                persisted = ok(owner.get(member_url,headers=headers))
                assert persisted["owner_principal_id"] == scope["organization"]
                assert persisted["cluster_id"] == scope["cluster"]
                assert persisted["replicas"] == 0 and persisted["backend"] == "Custom"
                assert persisted.get("pd_revision_status") is None
                assert owner.get(member_url,headers=denied).status_code in {403,404}
                assert not ok(owner.get("/v2/model-instances",headers=headers))["items"]
                assert not ok(owner.get("/v2/model-routes",headers=headers))["items"]
                print("REAL_SCOPED_CPU_MODEL_METADATA_AUTHORIZED_ZERO_REPLICAS_NO_PLAN_OR_ROUTE",flush=True)
            finally:
                ok(owner.delete(member_url,headers=headers))
            assert owner.get(member_url,headers=headers).status_code in {404,410}
        print("REAL_SERVER_PG_WORKER_REGISTERED_NO_DEVICES_STOCK_CAPS_CPU_HTTP_NO_MODEL",flush=True)

if __name__ == "__main__":
    import sys
    {"seed": seed, "verify": verify}[sys.argv[1]]()
