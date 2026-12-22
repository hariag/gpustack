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
    with httpx.Client(base_url=BASE, timeout=15) as owner:
        ok(owner.post("/auth/login", data={"username":scope["username"],
                                          "password":scope["password"]}))

        def ready():
            data = ok(owner.get("/v2/workers", headers=headers))
            return next((row for row in data["items"] if row["name"]=="scheduler-inventory-only"
                         and row["state"]=="ready" and not row["unreachable"]), None)

        worker = wait(ready, 100)
        wid = worker["id"]
        assert worker["cluster_id"] == scope["cluster"]
        assert worker["owner_principal_id"] == scope["organization"]
        inventory = worker["status"]["gpu_devices"]
        expected = set(Path("/registration/expected-uuid").read_text().splitlines())
        assert len(inventory) == 3 and all(d["vendor"].lower()=="nvidia" for d in inventory)
        assert {d["uuid"] for d in inventory} == expected
        assert len({d["index"] for d in inventory}) == 3
        assert not ok(owner.get("/v2/model-instances", headers=headers))["items"]
        # Ensure the normal Worker HTTP API is reachable over the internal bridge
        # before asking the Scheduler to evaluate the local model.
        link = f"http://{worker['ip']}:{worker['port']}/healthz"
        def worker_http_ready():
            try:
                response=httpx.get(link, timeout=2, trust_env=False)
                return response.status_code == 200
            except httpx.HTTPError:
                return False
        try:
            wait(worker_http_ready, 25)
        except AssertionError:
            try:
                alternate = httpx.get("http://worker:55688/healthz", timeout=3, trust_env=False)
                print("WORKER_ALIAS_HEALTH_STATUS", alternate.status_code, flush=True)
            except httpx.HTTPError as exc:
                print("WORKER_ALIAS_HEALTH_ERROR", type(exc).__name__, flush=True)
            raise
        print("STANDARD_WORKER_PRIVATE_DIRECT_HEALTH_OK", flush=True)
        print("REAL_INVENTORY_THREE_DISTINCT_NVIDIA_GPUS_NO_MODELS", flush=True)
        body = {
            "name": "qwen3-06b-isolated-scheduler-only",
            "source": "local_path",
            "local_path": "/model/Qwen3-0.6B",
            "cluster_id": scope["cluster"],
            "backend": "vLLM",
            "enable_model_route": False,
            "distributed_inference_across_workers": False,
            "backend_parameters": ["--tensor-parallel-size=1", "--max-model-len=2048",
                                   "--gpu-memory-utilization=0.30"],
            "roles": [{"name":"prefill","replicas":2}, {"name":"decode","replicas":1},
                      {"name":"router","replicas":1}],
            "disaggregation": {"mode":"vllm-nixl","topology":"pd"},
        }
        plan = ok(owner.post("/v2/pd-deployments/resolve", headers=headers,
                             json={"deployment":body}))
        if not plan.get("preview_token") or not plan.get("commit_context"):
            print("OFFICIAL_PD_PREVIEW_REFUSED",
                  [r.get("code") for r in plan.get("reasons", [])], flush=True)
            raise RuntimeError("official PD preview did not authorize a commit")
        body["pd_plan_commit"]={**plan["commit_context"], "preview_token":plan["preview_token"]}
        result=ok(owner.post("/v2/models", headers=headers, json=body))
        mid=result["id"]
        try:
            def assigned():
                items=ok(owner.get("/v2/model-instances", headers=headers))["items"]
                rows=[row for row in items if row["model_id"]==mid and row.get("worker_id")]
                engines=[r for r in rows if r.get("role") in {"prefill","decode"}]
                if sorted(r["role"] for r in engines) != ["decode","prefill","prefill"]:
                    return None
                slots=[(r.get("gpu_indexes") or []) for r in engines]
                if any(len(i)!=1 for i in slots):
                    return None
                if not all(r["worker_id"]==wid and r["owner_principal_id"]==scope["organization"]
                           and r.get("pd_revision_id") for r in engines):
                    return None
                if {i[0] for i in slots} != {d["index"] for d in inventory}:
                    return None
                if len({r.get("group_id") for r in engines})!=1 or not engines[0].get("group_id"):
                    return None
                assert all(r["state"] != "running" for r in engines)
                return rows

            try:
                observed=wait(assigned, 85)
            except AssertionError:
                rows=ok(owner.get("/v2/model-instances",headers=headers))["items"]
                print("OFFICIAL_REMAINING_PLACEMENT_STATE", [
                    (r.get("role"),r.get("state"),bool(r.get("worker_id")),
                     (r.get("state_message") or "")[:950]) for r in rows if r["model_id"]==mid
                ], flush=True)
                raise
            router=[r for r in observed if r.get("role")=="router"]
            assert all(not r.get("gpu_indexes") for r in router)
            print("REAL_SCHEDULER_ASSIGNED_2P1D_THREE_DISTINCT_LOCAL_GPU_SLOTS motors_not_started",
                  flush=True)
        finally:
            reply=owner.delete(f"/v2/models/{mid}", headers=headers)
            assert reply.status_code in (200,202,204), reply.status_code
            print("DISPOSABLE_MODEL_DELETE_ACCEPTED", flush=True)

if __name__ == "__main__":
    import sys
    {"seed": seed, "verify": verify}[sys.argv[1]]()
