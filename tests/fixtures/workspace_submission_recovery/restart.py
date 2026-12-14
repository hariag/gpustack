"""Two actual fixture ingress processes; isolated PG and real loopback CPU Qwen."""

import asyncio
import json
import multiprocessing as mp
import os
import re
import secrets
import ssl
import subprocess
import threading
import time
from contextlib import asynccontextmanager, closing
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import psycopg2
import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.exceptions import HTTPException as GPUHTTPException, register_handlers
from gpustack.api.workspace_browser_lab_router import _browser_and_session, _fresh_scope, _identity, _Reject
from gpustack.api.workspace_inference import CanonicalRoute, authorize_canonical_workspace_route
from gpustack.api.workspace_sse_capture import BoundWorkerSSE
from gpustack.api.workspace_target_lookup import select_workspace_local_target
from gpustack.api.workspace_worker_binding import DedicatedLabBinding, DedicatedPilotPolicy, bind_dedicated_workspace_worker
from gpustack.api.tenant import require_org_role
from gpustack.cmd.db_migration import _run_schema_upgrade
from gpustack.logging import setup_logging
from gpustack.routes import model_routes
from gpustack.schemas.principals import OrgRole, Principal, PrincipalMembership
from gpustack.security import JWTManager
from gpustack.server import db
from gpustack.server.init_db import create_db_and_tables, listen_events
from gpustack.server.workspace_submission_recovery import (
    SubmissionRoute, SubmissionScope, WorkspaceSubmissionJournal, WorkspaceSubmissionReview,
)
from gpustack.server.workspace_usage_bridge import WorkspaceUsageBridge, WorkspaceUsageNotAdmitted
from gpustack.server.workspace_usage_journal import JournalConflict
from previous import ACTOR, OWNER, MEMBER, ENGINE, PROMPT, ProductApp, QwenSocket, manage_pg

ROOT = Path(__file__).resolve().parent
ORIGIN = "https://fixture-recovery.invalid"
CONTRACT = "real-qwen-private-fixed-24-v1"


def db_url(pg, async_=False):
    return URL.create("postgresql+asyncpg" if async_ else "postgresql", username="postgres",
                      database="postgres", query={"host": pg, "port": "15432"})


def sql(pg, *, application=False, name="workspace_recovery_fixture"):
    return psycopg2.connect(host=pg, port=15432, user="workspace_recovery_writer" if application else "postgres",
                            dbname=name, connect_timeout=2, options="-c statement_timeout=2500 -c lock_timeout=1000")


def issuer(secret):
    return JWTManager(secret, expires_delta=timedelta(minutes=5))


def fake_browser_headers(cfg, *, who=ACTOR, consumer=None, key=None):
    product = ProductApp.__new__(ProductApp)
    product.signer = issuer(cfg["auth_secret"])
    result = {"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin", "X-Organization-Id": str(consumer or cfg["a"]),
              "Cookie": product.cookie(who)}
    if key is not None:
        result["X-Private-Fixture-Submission"] = str(key)
    return result


def isolated_app(cfg, stage, signal, gate):
    setup_logging()
    engine = create_async_engine(db_url(cfg["pg"], True), pool_size=3, max_overflow=0)
    db.engine = engine
    listen_events(engine)

    class Journal(WorkspaceSubmissionJournal):
        def reserve(self, attempt):
            value = super().reserve(attempt)
            if value.created and stage in ("reserve", "lost_ack"):
                signal.send((stage, os.getpid(), str(attempt.intent.operation_key)))
                if stage == "lost_ack":
                    raise TimeoutError("controlled reservation acknowledgement loss")
                assert gate.wait(3), "reserve barrier not owned"
            return value

        def record_engine(self, attempt, evidence):
            value = super().record_engine(attempt, evidence)
            if value and stage == "terminal":
                signal.send(("terminal", os.getpid(), str(attempt.intent.operation_key)))
                assert gate.wait(3), "terminal barrier not owned"
            return value

    bridge = WorkspaceUsageBridge(Journal(lambda: sql(cfg["pg"], application=True)), realm=cfg["realm"],
        invocation_contract=CONTRACT, grant_key=cfg["keys"][0], intent_key=cfg["keys"][1],
        evidence_key=cfg["keys"][2], db_seconds=3, enabled=True)
    review = WorkspaceSubmissionReview(bridge, enabled=True)
    route_id = CanonicalRoute(cfg["route"], cfg["b"])
    policy = DedicatedPilotPolicy(enabled=True, allowed=DedicatedLabBinding(*cfg["placement"]))
    app = FastAPI(docs_url=None, openapi_url=None, redirect_slashes=False)
    app.state.jwt_manager = issuer(cfg["auth_secret"])
    app.state.server_config = SimpleNamespace()
    register_handlers(app)

    async def auth(request, cookie, *, select_worker=False):
        async with AsyncSession(engine, expire_on_commit=False) as session:
            scope = await _fresh_scope(request, cookie, session)
            current = SubmissionScope(cfg["realm"], scope.actor_id, scope.current_principal_id)
            binding = SubmissionRoute(current, cfg["route"], cfg["b"], cfg["model"], CONTRACT)
            if not select_worker:
                return scope, binding, None
            canonical = await authorize_canonical_workspace_route(workspace=scope, route=route_id, session=session,
                                                                  published_name=cfg["model"])
            active = await select_workspace_local_target(session, canonical)
            target = None if active is None else await bind_dedicated_workspace_worker(session, active, policy=policy)
            if target is None:
                raise _Reject(503)
            return scope, binding, target

    @asynccontextmanager
    async def native(attempt, prompt):
        assert stage != "reserve", "a blocked reservation must not open the worker"
        assert attempt.target.active_target.decision.consumer_principal_id == cfg["a"]
        assert attempt.target.active_target.decision.route.owner_principal_id == cfg["b"]
        ended = False
        async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=cfg["engine_socket"],retries=0),
                base_url="http://fixture-engine",timeout=12,trust_env=False,follow_redirects=False) as c:
            async with c.stream("POST","/v1/chat/completions",json={"model":ENGINE,
                "messages":[{"role":"user","content":prompt}],"temperature":0,"max_tokens":24,
                "stream":True,"stream_options":{"include_usage":True},
                "chat_template_kwargs":{"enable_thinking":False}}) as r:
                async def chunks():
                    nonlocal ended
                    async for piece in r.aiter_raw():
                        yield piece
                    ended = True
                yield BoundWorkerSSE(attempt.attempt_id,attempt.target,r.status_code,
                    r.headers["content-type"],chunks(),lambda: ended)

    async def entry(request, op):
        try:
            cookie = _browser_and_session(request, ORIGIN,"https","fixture-recovery.invalid")

            async def current():
                _, bind, _ = await auth(request,cookie)
                return bind.scope

            async def visible(expected):
                async with AsyncSession(engine,expire_on_commit=False) as session:
                    scope = await _fresh_scope(request,cookie,session)
                    snapshot = SubmissionScope(cfg["realm"],scope.actor_id,scope.current_principal_id)
                    if expected != SubmissionRoute(snapshot,cfg["route"],cfg["b"],cfg["model"],CONTRACT):
                        return False
                    await authorize_canonical_workspace_route(workspace=scope,route=route_id,session=session,
                                                               published_name=cfg["model"])
                    return True

            if op == "prepare":
                _, binding, _ = await auth(request,cookie)
                ref = await review.prepare(binding,current_scope=current,visible=visible)
                return JSONResponse({"ref":str(ref)})
            ref = UUID(request.headers["X-Private-Fixture-Submission"])
            if op == "status":
                result = await review.status(ref,current_scope=current,visible=visible)
                return JSONResponse({"status":result.value})
            body = await request.json()
            _, _, vetted = await auth(request,cookie,select_worker=True)

            async def check(attempt):
                _, _, latest = await auth(request,cookie,select_worker=True)
                return _identity(latest) == _identity(vetted) and attempt.target is vetted

            return await review.prepare_response(ref,current_scope=current,visible=visible,vetted=vetted,
                model_id=cfg["model"],engine_model=ENGINE,prompt=body["prompt"],currently_authorized=check,
                stream_transport=native)
        except (WorkspaceUsageNotAdmitted,JournalConflict,_Reject,GPUHTTPException):
            return JSONResponse({"error":"unavailable"},status_code=404 if op=="status" else 409)
        except (TimeoutError, KeyError, ValueError):
            return JSONResponse({"error":"unavailable"},status_code=503)

    @app.post("/prepare")
    async def prepare(request:Request):
        return await entry(request,"prepare")

    @app.get("/status")
    async def status(request:Request):
        return await entry(request,"status")

    @app.post("/chat")
    async def chat(request:Request):
        return await entry(request,"chat")

    async def guarded(scope, receive, send):
        async def downstream(msg):
            # Only this test relay drops application bytes; no fake engine
            # evidence or fake successful browser receipt is recorded.
            if stage == "terminal" and scope.get("path")=="/chat" and msg.get("type")=="http.response.body":
                assert msg.get("more_body"), "completion unexpectedly escaped the barrier"
                return
            await send(msg)
        await app(scope,receive,downstream)

    return guarded


def launch(cfg, stage, socket, signal, gate):
    app = isolated_app(cfg, stage, signal, gate)
    uvicorn.run(app, uds=str(socket), ssl_certfile=str(ROOT/"cert.pem"), ssl_keyfile=str(ROOT/"key.pem"),
                proxy_headers=False, access_log=False, lifespan="off",log_level="warning", timeout_keep_alive=2)


class Entry:
    def __init__(self, cfg, stage, name):
        self.cfg=cfg
        self.socket=ROOT/(name+".sock")
        ctx=mp.get_context("spawn")
        self.receiver, sender=ctx.Pipe(duplex=False)
        self.gate=ctx.Event()
        self.child=ctx.Process(target=launch,args=(cfg,stage,str(self.socket),sender,self.gate),daemon=False)
        self.child.start()
        sender.close()
        try:
            deadline=time.monotonic()+12
            while time.monotonic()<deadline:
                assert self.child.is_alive(),f"fixture ingress {name} exited"
                if self.socket.is_socket():
                    try:
                        if self.request("GET","/status",key=uuid4()).status_code==404: return
                    except httpx.TransportError:
                        pass
                time.sleep(.06)
            raise RuntimeError("fixture ingress readiness timeout")
        except BaseException:
            self.close()
            raise

    def request(self, method, path, *, key=None, who=ACTOR, consumer=None, prompt=None):
        headers=fake_browser_headers(self.cfg,who=who,consumer=consumer,key=key)
        ctx=ssl.create_default_context(cafile=str(ROOT/"cert.pem"))
        with httpx.Client(base_url=ORIGIN,transport=httpx.HTTPTransport(uds=str(self.socket),verify=ctx,retries=0),
                          trust_env=False,follow_redirects=False,timeout=18) as cli:
            return cli.request(method,path,headers=headers,**({} if prompt is None else {"json":{"prompt":prompt}}))

    def stop_abruptly(self):
        assert self.child.is_alive()
        self.child.kill()
        self.child.join(6)
        assert self.child.exitcode == -9

    def close(self):
        if self.child.is_alive():
            self.child.terminate()
            self.child.join(5)
        if self.child.is_alive():
            self.child.kill()
            self.child.join(4)
        assert not self.child.is_alive()
        self.receiver.close()
        if self.socket.is_socket():
            self.socket.unlink()


def exact_rows(cfg, ref):
    with closing(sql(cfg["pg"])) as c, c.cursor() as cur:
        cur.execute("""SELECT count(a.attempt_id),count(e.attempt_id),count(o.attempt_id)
            FROM workspace_usage_pilot.submission s
            LEFT JOIN workspace_usage_pilot.attempt a USING(realm,actor,consumer,operation_key)
            LEFT JOIN workspace_usage_pilot.engine_terminal e USING(realm,actor,consumer,operation_key)
            LEFT JOIN workspace_usage_pilot.stream_outcome o USING(realm,actor,consumer,operation_key)
            WHERE s.realm=%s AND s.actor=%s AND s.consumer=%s AND s.operation_key=%s
            GROUP BY s.operation_key""",(str(cfg["realm"]),cfg["actor"],cfg["a"],ref))
        return cur.fetchone()


def native_count(owned):
    lines=owned.log.read_text(errors="replace").splitlines()
    return len({m.group(1) for line in lines if (m:=re.search(r"\btask\s+(\d+)\s*\|\s*(?:processing task|new prompt)",line))})


async def seed(pg,cfg):
    product=ProductApp.__new__(ProductApp)
    product.signer=issuer(cfg["auth_secret"])
    engine=create_async_engine(db_url(pg,True),pool_size=3,max_overflow=0)
    db.engine=engine
    listen_events(engine)
    await create_db_and_tables(engine)
    product.factory=lambda: AsyncSession(engine,expire_on_commit=False)
    await product._seed()
    async with product.factory() as ses:
        maria=(await ses.exec(select(Principal).where(Principal.name==MEMBER))).one()
        ses.add(PrincipalMembership(parent_principal_id=product.a,member_principal_id=maria.id,role=OrgRole.MEMBER))
        await ses.commit()
    cfg.update(a=product.a,b=product.b,actor=product.actor_id,route=product.route_id,model=product.label)
    cfg["placement"] = tuple(product.policy.allowed.__dict__.values())
    assert len(cfg["placement"])==4
    await engine.dispose()


async def revoke(cfg):
    engine=create_async_engine(db_url(cfg["pg"],True),pool_size=3,max_overflow=0)
    db.engine=engine
    listen_events(engine)
    app=FastAPI(docs_url=None,openapi_url=None,redirect_slashes=False)
    app.state.jwt_manager=issuer(cfg["auth_secret"])
    app.state.server_config=SimpleNamespace()
    register_handlers(app)
    app.include_router(model_routes.router,prefix="/v2/model-routes",dependencies=[Depends(require_org_role(OrgRole.OWNER))])
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=ORIGIN,trust_env=False) as c:
            path=f"/v2/model-routes/{cfg['route']}/access"
            async def call(who):
                return (await c.post(path,json={"principals":[]},headers=fake_browser_headers(cfg,who=who,consumer=cfg["b"]))).status_code
            assert await call(MEMBER)==403
            assert await call(OWNER)==200
    finally:
        await engine.dispose()


def run(cfg,worker):
    opened = []
    def entry(stage,label):
        obj=Entry(cfg,stage,label)
        opened.append(obj)
        return obj

    try:
        b=entry("normal","b")
        assert native_count(worker)==0
        refs={}
        for stage, rows, jobs, expected in [
            ("reserve",(1,0,0),0,"execution_unconfirmed"),
            ("terminal",(1,1,0),1,"engine_confirmed"),
            ("lost_ack",(1,0,0),1,"execution_unconfirmed"),
        ]:
            a=entry(stage,"a-"+stage)
            assert b.child.pid!=a.child.pid
            response=a.request("POST","/prepare")
            assert response.status_code==200
            ref=response.json()["ref"]
            refs[stage]=ref
            assert exact_rows(cfg,ref)==(0,0,0)
            captures=[]
            def browser_client():
                try:
                    # Consume the actual downstream response up to failure. No
                    # fixture mode may hand it buffered Qwen output.
                    res=a.request("POST","/chat",key=ref,prompt=PROMPT)
                    captures.append(("response",res.status_code,bool(res.content)))
                except httpx.TransportError:
                    captures.append(("lost",))
            browser=threading.Thread(target=browser_client,daemon=True)
            browser.start()
            assert a.receiver.poll(20),f"native barrier not reached: {stage} {captures}"
            assert a.receiver.recv() == (stage,a.child.pid,ref)
            assert exact_rows(cfg,ref)==rows
            assert native_count(worker)==jobs
            if stage!="lost_ack": a.stop_abruptly()
            browser.join(6)
            assert not browser.is_alive()
            assert captures==([("response",503,True)] if stage=="lost_ack" else [("lost",)])
            status=b.request("GET","/status",key=ref)
            assert status.status_code==200 and status.json()=={"status":expected}
            assert b.request("POST","/chat",key=ref,prompt=PROMPT).status_code==409
            assert b.request("POST","/chat",key=ref,prompt="A changed synthetic intent").status_code==409
            assert exact_rows(cfg,ref)==rows and native_count(worker)==jobs
            assert b.request("GET","/status",key=ref,consumer=cfg["b"]).status_code==404
            assert b.request("GET","/status",key=ref,who=MEMBER).status_code==404
            assert b.request("GET","/status",key=uuid4()).status_code==404
            print("CROSS_PROCESS",stage,"independent_A_B",rows,"jobs",jobs,"status",expected,"replayed_jobs",0,flush=True)
            a.close()

        same=b.request("POST","/prepare").json()["ref"]
        assert same not in refs.values() and exact_rows(cfg,same)==(0,0,0)
        repeated=b.request("POST","/chat",key=same,prompt=PROMPT)
        assert repeated.status_code==200 and json.loads(repeated.text.splitlines()[-1])[0]=="finish"
        deadline=time.monotonic()+3
        while exact_rows(cfg,same)!=(1,1,1) and time.monotonic()<deadline:
            time.sleep(.035)
        assert exact_rows(cfg,same)==(1,1,1) and native_count(worker)==2
        assert b.request("GET","/status",key=same).json()=={"status":"engine_confirmed"}
        asyncio.run(revoke(cfg))
        assert b.request("GET","/status",key=same).status_code==404
        assert b.request("POST","/chat",key=same,prompt=PROMPT).status_code==409
        assert exact_rows(cfg,same)==(1,1,1) and native_count(worker)==2
        print("INTENTIONAL_REPEAT_NEW_KEY workers=2, PREVIOUS_RETRIES=0, REAL_OWNER_REVOKE_STATUS_DENIED",flush=True)
        print("PRIVATE_TWO_PROCESS_REAL_QWEN_PASS",flush=True)
    finally:
        for process in reversed(opened):
            if not process.receiver.closed:
                process.close()


def main():
    assert set(p.name for p in Path("/sys/class/net").iterdir())=={"lo"}
    setup_logging()
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-noenc","-days","1",
        "-subj","/CN=fixture-recovery.invalid","-addext","subjectAltName=DNS:fixture-recovery.invalid",
        "-keyout",str(ROOT/"key.pem"),"-out",str(ROOT/"cert.pem")],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=12)
    pg,ctl=manage_pg(ROOT)
    try:
        _run_schema_upgrade(db_url(str(pg)).render_as_string(hide_password=False))
        cfg={"pg":str(pg),"realm":uuid4(),"keys":tuple(secrets.token_bytes(32) for _ in range(3)),
             "auth_secret":secrets.token_hex(48)}
        asyncio.run(seed(str(pg),cfg))
        with closing(sql(cfg["pg"],name="postgres")) as c:
            c.autocommit=True
            with c.cursor() as cur:
                cur.execute("CREATE ROLE workspace_recovery_writer LOGIN")
                cur.execute("CREATE DATABASE workspace_recovery_fixture")
        with closing(sql(cfg["pg"])) as c:
            with c,c.cursor() as cur:
                cur.execute((ROOT/"journal.sql").read_text())
                cur.execute((ROOT/"submission.sql").read_text())
                cur.execute("GRANT USAGE ON SCHEMA workspace_usage_pilot TO workspace_recovery_writer")
                cur.execute("GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA workspace_usage_pilot TO workspace_recovery_writer")
        worker=QwenSocket(ROOT)
        try:
            cfg["engine_socket"]=worker.socket
            run(cfg,worker)
        finally:
            worker.stop()
    finally:
        subprocess.run(ctl+["-m","fast","-w","stop"],check=True,timeout=18)


if __name__=="__main__":
    main()
