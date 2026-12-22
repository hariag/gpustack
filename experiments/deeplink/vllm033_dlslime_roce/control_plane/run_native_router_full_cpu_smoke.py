"""Exercise the actual Router + Python Worker + official DLSlime using CPU model doubles."""
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import tempfile
from time import time_ns

import aiohttp.web
import httpx

from dlrouter.api.app import create_app
from dlrouter.backends.pd.selection import PDPair
from dlrouter.config import RouterConfig
from dlrouter.constants import BackendType,ServingStrategy

from native_staged_router import ManagedBW150LocalBackend,RequestDrain
from session_ledger import Role,Worker
from worker_dlrouter_stage import AdmittedRequest,SameWorkerStageCoordinator
from worker_sidecar_supervisor import ReviewedProgram,RoleRuntime,RoleSupervisor

logging.basicConfig(level=logging.INFO,format="%(message)s")
MODEL="private-cpu-shapes"
LAYOUT="b"*64
TREE="c"*64
PAYLOAD=bytes(range(256))*(5505024//256)
KEY="offline_private_loopback_test_key_99999"

async def start_cpu_worker(role,state,stage):
    app=aiohttp.web.Application()
    async def models(_):
        return aiohttp.web.json_response({"data":[{"id":MODEL}]})
    async def ready(_):
        return aiohttp.web.Response(text="OK")
    async def completion(request):
        body=await request.json()
        transfer=body["kv_transfer_params"]
        attempt=transfer["dlslime_attempt"]
        packet=stage/(attempt+".kv")
        if role=="source":
            state["source"]+=1
            packet.write_bytes(PAYLOAD if not state["bad"] else b"Z"+PAYLOAD[1:])
            offer=dict(version=1,attempt=attempt,tenant="local-lab",generation="1/0",
                       prompt_fingerprint=hashlib.sha256(json.dumps(body["prompt"][:-1],
                           separators=(",",":")).encode()).hexdigest(),layout_fingerprint=LAYOUT,
                       tokens=48,nbytes=len(PAYLOAD),payload_sha256=hashlib.sha256(PAYLOAD).hexdigest(),
                       expires_ns=time_ns()+20_000_000_000)
            return aiohttp.web.json_response({"kv_transfer_params":{"dlslime_stage_offer":offer}})
        state["sink"]+=1
        assert packet.read_bytes()==PAYLOAD
        return aiohttp.web.json_response({"choices":[{"text":"fixed CPU fixture acknowledgement"}]})
    app.add_routes([aiohttp.web.get("/v1/models",models),aiohttp.web.get("/health",ready),
                    aiohttp.web.post("/v1/completions",completion)])
    runner=aiohttp.web.AppRunner(app)
    await runner.setup()
    site=aiohttp.web.TCPSite(runner,"127.0.0.1",0)
    await site.start()
    return runner,f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"

async def main():
    here=Path(__file__).resolve().parent
    cp=Path(os.environ["SMOKE_DLSLIME_PYTHON"])
    script=here/"worker_dlslime_tcp_sidecar.py"
    mode=("PYTHONPATH",os.environ["SMOKE_DLSLIME_SITE"])
    libs=("LD_LIBRARY_PATH",os.environ["SMOKE_DLSLIME_LIBS"])
    program=ReviewedProgram(cp,script,hashlib.sha256(script.read_bytes()).hexdigest(),
                            "loopback-tcp",(mode,libs),"loopback-tcp")
    with tempfile.TemporaryDirectory(prefix="router-cpu-") as tmp:
        base=Path(tmp)
        sup={}
        endpoints={}
        runners=[]
        stage_dirs={}
        state=dict(source=0,sink=0,bad=False)
        try:
            for count,role in enumerate((Role.SOURCE,Role.SINK),1):
                stamp=RoleRuntime(Worker(role,"1",str(count),"1/0","model/rev/exec","e"*64),
                                  f"managed-{count}",TREE,f"physical-fixture-{count}")
                stage,ctrl=base/f"s{count}",base/f"c{count}"
                stage.mkdir(mode=0o700);ctrl.mkdir(mode=0o700)
                stage_dirs[role]=stage
                sup[role]=RoleSupervisor(ctrl,stage,stamp,program,lambda s=stamp:s,lambda _:True)
                resource,url=await start_cpu_worker(role.value,state,stage)
                runners.append(resource);endpoints[role]=url
            pair=PDPair(endpoints[Role.SOURCE],endpoints[Role.SINK])
            co=SameWorkerStageCoordinator(pair=pair,source=sup[Role.SOURCE],sink=sup[Role.SINK])
            backend=ManagedBW150LocalBackend(coordinator=co,pair=pair,model=MODEL,
                layout_sha256=LAYOUT,model_tree_sha256=TREE,source_attempt=(1,0),sink_attempt=(2,0),
                drain=RequestDrain(lambda *_:False))
            cfg=RouterConfig(backend_type=BackendType.VLLM,serving_strategy=ServingStrategy.DISTSERVE,
                             backend_config={"prefill_urls":pair.prefill_url,"decode_urls":pair.decode_url,"models":MODEL},
                             api_keys=[KEY],cache_status=False)
            app=create_app(cfg,backend_override=backend)
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://lab",
                                              headers={"Authorization":"Bearer "+KEY}) as client:
                    for _ in range(100):
                        found=await client.get("/v1/models")
                        if MODEL in {m["id"] for m in found.json()["data"]}: break
                        await asyncio.sleep(.05)
                    assert MODEL in {m["id"] for m in found.json()["data"]}
                    knobs={"model":MODEL,"prompt":[100]*49,"max_tokens":2,"temperature":0,"stream":False}
                    accepted=await client.post("/v1/completions",json=knobs)
                    assert accepted.status_code==200,(accepted.status_code,accepted.text)
                    assert state["source"]==state["sink"]==1
                    assert accepted.json()["choices"][0]["text"]=="fixed CPU fixture acknowledgement"
                    print("PASS real router request forwarded after verified byte transfer",flush=True)
                    state["bad"]=True
                    rejected=await client.post("/v1/completions",json=knobs)
                    assert rejected.status_code==502 and state["source"]==2 and state["sink"]==1
                    assert not co.reap()
                    assert all(not list(p.iterdir()) for p in base.iterdir())
                    print("PASS corrupted staged CPU payload rejected; no Decode call or staged files",flush=True)
                    assert co.close()==()
                    try: co.reserve(pair,AdmittedRequest("fresh","local-lab","f"*32,"a"*64,48,LAYOUT,TREE))
                    except ValueError: pass
                    else: raise AssertionError("closed router accepted a new attempt")
        finally:
            for item in sup.values():
                assert not item.close()
            for item in runners:
                await item.cleanup()

asyncio.run(main())
