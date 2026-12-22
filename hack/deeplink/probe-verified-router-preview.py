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
        from importlib.metadata import version
        assert version("gpustack-runner") == "0.1.34.post7"
        worker_info = worker["status"]
        kernel=worker_info.get("kernel") or {}
        print("REGISTERED_WORKER_PLATFORM", {
            "system":kernel.get("name"), "architecture":kernel.get("architecture"),
            "pd_execution_versions":worker_info.get("pd_execution_versions"),
            "pd_execution_features":worker_info.get("pd_execution_features"),
        }, flush=True)
        base = {
            "name": "qwen3-06b-private-preview-only",
            "source": "local_path",
            "local_path": "/model/Qwen3-0.6B",
            "cluster_id": scope["cluster"],
            "backend": "vLLM",
            "image_name": "127.0.0.1:32391/gpustack-dynamo-vllm-lmcache@sha256:37177d4f80e532a6caec65a686b8c9d36b95799c73516eaa75ee1745450518a0",
            "distributed_inference_across_workers": False,
            "backend_parameters": ["--tensor-parallel-size=1", "--max-model-len=2048",
                                   "--gpu-memory-utilization=0.30"],
            "roles": [{"name":"prefill","replicas":2}, {"name":"decode","replicas":1},
                      {"name":"router","replicas":1}],
            "disaggregation": {"mode":"vllm-nixl","topology":"pd"},
        }
        import asyncio
        async def inspect_platform():
            from sqlalchemy import text
            from sqlmodel.ext.asyncio.session import AsyncSession
            from gpustack.server.init_db import init_db_engine
            from gpustack.server.pd import mode_resolver as m
            from gpustack.routes.pd_modes import PDDeploymentResolveRequest
            model = PDDeploymentResolveRequest.model_validate({"deployment":base}).deployment
            engine = await init_db_engine("postgresql://qa_native@127.0.0.1:55432/native_private")
            try:
                async with AsyncSession(engine) as session:
                    await session.exec(text("SET TRANSACTION READ ONLY"))
                    workers, catalog, backends, overrides, images = await m._load_resolution_workers_and_catalogs(
                        session, model, owner_principal_id=scope["organization"],
                        cluster_id=scope["cluster"], resolution_context=None)
                    _, _, preferred, router_workers, _ = m._collect_role_runners_and_workers(
                        model, workers, ("prefill","decode"), "nvidia", overrides, backends)
                    eligible = m._execution_compatible_workers(router_workers, m.PD_EXECUTION_SCHEMA_VERSION)
                    platforms = m._cpu_role_platforms(eligible) if workers else None
                    choices = images.programs("vLLM Router", include_deprecated=True)
                    print("ACTUAL_RESOLVER_PLATFORM_AND_CATALOG", {
                        "worker_versions": [w.worker_version for w in workers],
                        "selected_count": len(router_workers), "eligible_count": len(eligible),
                        "preferred": preferred, "platforms": sorted(platforms) if platforms is not None else None,
                        "candidates": sorted({(x.program.version,x.image.platform,x.image.release,x.image.priority) for x in choices}),
                    }, flush=True)
            finally:
                await engine.dispose()
        asyncio.run(inspect_platform())
        for label, router, features in (
            ("normal", {"name":"router","replicas":1}, []),
            ("reviewed-legacy-version", {"name":"router","replicas":1,"backend_version":"0.1.17"}, []),
            ("canonical-legacy", {"name":"router","replicas":1,"image_name":"vllm/vllm-router:v0.1.17"}, []),
            ("canonical-legacy-kv-events", {"name":"router","replicas":1,"image_name":"vllm/vllm-router:v0.1.17"}, ["kv_event_routing"]),
            ("native-kv-events", {"name":"router","replicas":1}, ["kv_event_routing"]),
        ):
            request = {
                **base, "roles":[*base["roles"][:2], router],
                "disaggregation":{**base["disaggregation"],"features":features},
            }
            reply = ok(owner.post("/v2/pd-deployments/resolve", headers=headers,
                                  json={"deployment":request}))
            roles=(reply.get("plan") or {}).get("roles") or {}
            router_artifact=(roles.get("router") or {}).get("artifact") or {}
            print("STANDARD_PREVIEW_ONLY", label, {
                "status":reply.get("status"),
                "token_available":bool(reply.get("preview_token")),
                "router_platform":router_artifact.get("platform"),
                "router_manifest_digest":router_artifact.get("manifest_digest"),
                "reasons":[{k: r.get(k) for k in ("code","role","params","message")}
                           for r in reply.get("reasons",[])],
            }, flush=True)
        if os.environ.get("GPUSTACK_PD_OPERATOR_ENGINE_EVIDENCE_FILE"):
            from hashlib import sha256
            from time import time
            from gpustack.server.pd.operator_catalog import active_operator_facts
            from gpustack.server.pd.operator_engine_facts import AuthorizedScope
            assert "operator-engine-evidence-v1" not in worker_info["pd_execution_features"]
            path = Path(os.environ["GPUSTACK_PD_OPERATOR_ENGINE_EVIDENCE_FILE"])
            role_version_request = {**base, "roles":[*base["roles"][:2],
                                                     {"name":"router","replicas":1,"backend_version":"0.1.17"}]}
            preview = lambda: ok(owner.post("/v2/pd-deployments/resolve", headers=headers,
                                          json={"deployment":role_version_request}))
            before = preview()
            assert not active_operator_facts().enabled
            repository, manifest = base["image_name"].split("@")
            receipt = sha256(Path("/state/engine-probe-receipt.json").read_bytes()).hexdigest()
            rows = [{
                "scope":{"principal_id":scope["organization"],"cluster_id":scope["cluster"]},
                "role":role, "repository":repository, "manifest_digest":manifest,
                "config_digest":"sha256:26a0b9eeec3868f7084e94a4075483340046a311f246868405bbe4882876bdff",
                "platform":"linux/amd64", "engine_version":"0.33.0",
                "dependencies":{"vllm":"0.33.0","nixl":"1.5.0","lmcache":"0.5.7.post1"},
                "probe_receipt_digest":f"sha256:{receipt}",
                "valid_until":int(time())+120, "cuda_runtime_version":"13.0",
            } for role in ("prefill","decode")]
            with os.fdopen(os.open(path,os.O_CREAT | os.O_EXCL | os.O_WRONLY,0o600),"w") as out:
                json.dump({"schema_version":1,"engines":rows},out)
            fact = active_operator_facts()
            assert fact.enabled and all(fact.lookup(AuthorizedScope(scope["organization"],scope["cluster"]),
                                                     role,base["image_name"],"linux/amd64",now=int(time()))
                                        for role in ("prefill","decode"))
            after = preview()
            codes = lambda obj:sorted((r["code"],r.get("role") or "") for r in obj.get("reasons",[]))
            expected = sorted((code, role) for code in ("version_unconfirmed","connector_dependency_unconfirmed")
                              for role in ("prefill","decode"))
            assert all(pair in codes(before) and pair in codes(after) for pair in expected)
            assert before["status"]==after["status"]=="needs_confirmation"
            assert all(not role.get("artifact",{}).get("operator_receipt_digest")
                       for role in (after.get("plan") or {}).get("roles",{}).values()
                       if role.get("artifact"))
            path.unlink()
            print("REAL_SERVER_MEASURED_FACT_WITHOUT_PROTECTED_WORKER_STAYS_UNCONFIRMED",flush=True)
        assert not ok(owner.get("/v2/model-instances", headers=headers))["items"]
        print("NO_MODEL_OR_PD_MEMBERS_WERE_CREATED", flush=True)

if __name__ == "__main__":
    import sys
    {"seed": seed, "verify": verify}[sys.argv[1]]()
