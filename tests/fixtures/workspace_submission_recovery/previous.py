import asyncio, os, secrets, socket, ssl, subprocess, time, threading, json
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import httpx, uvicorn
from fastapi import FastAPI, Depends
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import select, text
from sqlmodel.ext.asyncio.session import AsyncSession
from gpustack.api.auth import SESSION_COOKIE_NAME
from gpustack.api.tenant import require_org_role
from gpustack.api.exceptions import register_handlers
from gpustack.api.workspace_browser_lab_router import LabModel, LabSettings, create_workspace_browser_lab_router
from gpustack.api.workspace_sse_capture import BoundWorkerSSE
from gpustack.api.workspace_worker_binding import DedicatedLabBinding, DedicatedPilotPolicy
from gpustack.logging import setup_logging
from gpustack.routes import model_routes
from gpustack.schemas.clusters import Cluster, ClusterProvider, ClusterStateEnum
from gpustack.schemas.config import ModelInstanceProxyModeEnum
from gpustack.schemas.links import ModelRoutePrincipalLink
from gpustack.schemas.model_routes import AccessPolicyEnum, ModelRoute, ModelRouteTarget, effective_route_name
from gpustack.schemas.models import Model, ModelInstance, ModelInstanceStateEnum, SourceEnum
from gpustack.schemas.principals import OrgRole, Principal, PrincipalType, PrincipalMembership
from gpustack.schemas.workers import Worker, WorkerStateEnum
from gpustack.security import JWTManager
from gpustack.server import db
from gpustack.server.init_db import listen_events, create_db_and_tables
from gpustack.cmd.db_migration import _run_schema_upgrade

ACTOR='fixture-alice'
OWNER='fixture-bob'
MEMBER='fixture-maria'
OUTSIDER='fixture-unaffiliated'
ENGINE='qwen3-0.6b-org-cpu'
PROMPT='Say hello in one short sentence. Do not explain.'
def manage_pg(root):
    root.chmod(0o755)
    pg=root/'pg-isolated'; pg.mkdir(mode=0o700)
    import pwd
    u=pwd.getpwnam('postgres');os.chown(pg,u.pw_uid,u.pw_gid)
    b=Path('/usr/lib/postgresql/17/bin')
    ctl=['runuser','-u','postgres','--',str(b/'pg_ctl'),'-D',str(pg/'db')]
    subprocess.run(['runuser','-u','postgres','--',str(b/'initdb'),'-D',str(pg/'db'),'--auth-local=trust','--auth-host=reject'],stdout=subprocess.DEVNULL,check=True,timeout=25)
    subprocess.run(ctl+['-l',str(pg/'postgres.log'),'-o',f"-c listen_addresses='' -k {pg} -p 15432",'-w','start'],check=True,timeout=20)
    return pg,ctl

def event(delta=None,reason=None,usage=None):
    return ('data: '+json.dumps({'id':'fixture-attempt','object':'chat.completion.chunk','model':ENGINE,
        'choices':[] if delta is None else [{'index':0,'delta':delta,'finish_reason':reason}],'usage':usage},
        ensure_ascii=True)+'\r\n\r\n').encode()

class QwenSocket:
    def __init__(self,root):
        assert set(p.name for p in Path('/sys/class/net').iterdir())=={'lo'}
        assert not list(Path('/dev').glob('nvidia*'))
        assert os.statvfs('/engine').f_flag & os.ST_RDONLY and os.statvfs('/model.gguf').f_flag & os.ST_RDONLY
        d=root/'cpu-worker'
        d.mkdir(mode=0o755)
        os.chown(d,65534,65534)
        self.socket=str(d/'qwen.sock');self.log=d/'engine.log'
        env=dict(PATH='/usr/bin:/bin',HOME=str(d),LD_LIBRARY_PATH='/engine',
            OMP_NUM_THREADS='2',CUDA_VISIBLE_DEVICES='',NVIDIA_VISIBLE_DEVICES='void')
        out=subprocess.run(['/usr/bin/ldd','/engine/llama-server'],env=env,capture_output=True,text=True,check=True,timeout=10)
        assert 'not found' not in out.stdout
        cmd=['runuser','-u','nobody','--','env','LD_LIBRARY_PATH=/engine','OMP_NUM_THREADS=2','/engine/llama-server','-m','/model.gguf','--host',
            self.socket,'--alias',ENGINE,'-ngl','0','-t','2','-c','1024','-np','1','--no-webui','--offline','--log-verbosity','4']
        with self.log.open('wb') as log:
            self.worker=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,env=dict(env,PATH='/usr/sbin:/usr/bin:/sbin:/bin'),start_new_session=True)
        try:
            deadline=time.monotonic()+40
            with httpx.Client(transport=httpx.HTTPTransport(uds=self.socket,retries=0),base_url='http://fixture-engine',timeout=2,trust_env=False) as cli:
                while time.monotonic()<deadline:
                    if self.worker.poll() is not None:raise RuntimeError('actual owned CPU worker exited while starting')
                    try:
                        if cli.get('/health').status_code==200:break
                    except (OSError,httpx.TransportError):pass
                    time.sleep(.25)
                else:raise RuntimeError('actual owned CPU worker readiness timeout')
        except BaseException:
            self.stop();raise
        print('VERIFIED_QWEN_READY previous pinned public b10362/Qwen3 0.6B artifacts; container no NIC except lo, no GPU',flush=True)
    def jobs(self):
        import re
        lines=self.log.read_text(errors='replace').splitlines()
        posts=[x for x in lines if re.search(r'POST\s+(?:/v1/chat/completions|[^ ]*/v1/chat/completions)',x)]
        jobs={m.group(1) for x in lines if (m:=re.search(r'\btask\s+(\d+)\s*\|\s*(?:processing task|new prompt)',x))}
        if not posts and not jobs:print('NATIVE_ENGINE_SYNTHETIC_LOG_TAIL', '\n'.join(lines[-32:])[:4800],flush=True)
        print('NATIVE_ENGINE_OBSERVATIONS',len(posts),len(jobs),flush=True)
        return len(posts) or len(jobs)
    def stop(self):
        import signal
        if self.worker.poll() is None:
            os.killpg(self.worker.pid,signal.SIGTERM)
            try:self.worker.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(self.worker.pid,signal.SIGKILL);self.worker.wait(timeout=5)
        if Path(self.socket).is_socket():Path(self.socket).unlink()

class ProductApp:
    def __init__(self, root, hostname, key, cert, client_cert, qwen):
        self.qwen=qwen
        self.opens=0
        self.closed=0
        self.opened_ids=[]
        self.original_usage=[]
        self.original_eof=0
        self.requests=[]
        self.release=threading.Event()
        self.ready=threading.Event()
        self.root=root;self.hostname=hostname
        self.key=key;self.cert=cert;self.client_cert=client_cert
        self.signer=JWTManager(secrets.token_hex(48),expires_delta=timedelta(minutes=5))
        self.pg,self.ctl=manage_pg(root)
        sync_url=URL.create('postgresql',username='postgres',database='postgres',query={'host':str(self.pg),'port':'15432'}).render_as_string(hide_password=False)
        _run_schema_upgrade(sync_url)
        self.url=URL.create('postgresql+asyncpg',username='postgres',database='postgres',query={'host':str(self.pg),'port':'15432'})
        self.problem=None
        self.thread=threading.Thread(target=self._main,daemon=True)
        self.thread.start()
        if not self.ready.wait(28) or self.problem is not None:
            subprocess.run(self.ctl+['-m','fast','-w','stop'],timeout=15)
            raise RuntimeError('candidate app startup '+repr(self.problem))
    def _main(self):
        try: asyncio.run(self._run())
        except BaseException as e:
            self.problem=e;self.ready.set()
    def cookie(self, who, signer=None):
        return f'{SESSION_COOKIE_NAME}={(signer or self.signer).create_jwt_token(username=who)}'
    async def _seed(self):
        async with self.factory() as s:
            a=Principal(name='fixture-org-a',kind=PrincipalType.ORG)
            b=Principal(name='fixture-org-b',kind=PrincipalType.ORG)
            people=[Principal(name=n,kind=PrincipalType.USER) for n in (ACTOR,OWNER,MEMBER,OUTSIDER)]
            sys=Principal(name='fixture-system-worker',kind=PrincipalType.SYSTEM)
            s.add_all([a,b,sys,*people]);await s.flush()
            alice,bob,maria,outsider=people
            memberships=[PrincipalMembership(parent_principal_id=o.id,member_principal_id=p.id,role=r)
                for o,p,r in [(a,alice,OrgRole.OWNER),(b,alice,OrgRole.MEMBER),(b,bob,OrgRole.OWNER),(b,maria,OrgRole.MEMBER)]]
            cluster=Cluster(name='gateway-fixture-cluster',owner_principal_id=b.id,provider=ClusterProvider.Docker,state=ClusterStateEnum.READY)
            s.add_all([cluster,*memberships]);await s.flush()
            model=Model(name='gateway-fixture-model',owner_principal_id=b.id,cluster_id=cluster.id,
                source=SourceEnum.LOCAL_PATH,local_path='/fixture-no-artifact',replicas=0,ready_replicas=0,
                categories=['llm'],backend='vLLM',distributed_inference_across_workers=False)
            worker=Worker(name='gateway-fixture-worker',hostname='fixture-worker.invalid',ip='127.0.0.1',ifname='lo',
                port=9,worker_uuid=str(uuid4()),cluster_id=cluster.id,owner_principal_id=b.id,system_principal_id=sys.id,
                state=WorkerStateEnum.READY,proxy_mode=ModelInstanceProxyModeEnum.WORKER,heartbeat_time=datetime.now(timezone.utc),
                unreachable=False,token=None)
            route=ModelRoute(name='gateway-fixture-route',owner_principal_id=b.id,access_policy=AccessPolicyEnum.ALLOWED_PRINCIPALS)
            s.add_all([model,worker,route]);await s.flush()
            instance=ModelInstance(name='gateway-fixture-model-instance',source=model.source,local_path=model.local_path,
                model_id=model.id,model_name=model.name,cluster_id=cluster.id,owner_principal_id=b.id,
                state=ModelInstanceStateEnum.RUNNING,port=9,worker_id=worker.id)
            target=ModelRouteTarget(name=route.name,route_name=route.name,route_id=route.id,model_id=model.id)
            grant=ModelRoutePrincipalLink(route_id=route.id,principal_id=a.id)
            s.add_all([instance,target,grant]);await s.flush()
            self.a,self.b,self.route_id,self.actor_id=a.id,b.id,route.id,alice.id
            self.label=effective_route_name(route.name,b.name,False)
            self.policy=DedicatedPilotPolicy(enabled=True,allowed=DedicatedLabBinding(model.id,worker.id,sys.id,cluster.id))
            await s.commit()
        async with self.factory() as check:
            assert (await check.exec(text("SELECT count(*) FROM non_admin_user_models WHERE user_id=:who AND id=:route AND via_principal_id=:org").bindparams(who=self.actor_id,route=self.route_id,org=self.a))).one()[0]==1
        print('FRESH_POSTGRES actual migrated scope projection contains only intended fixture share',flush=True)
    async def _run(self):
        self.loop=asyncio.get_running_loop()
        self.engine=create_async_engine(self.url,pool_size=5,max_overflow=0)
        db.engine=self.engine
        listen_events(self.engine)
        await create_db_and_tables(self.engine)
        self.factory=lambda:AsyncSession(self.engine,expire_on_commit=False)
        await self._seed()
        a=FastAPI(redirect_slashes=False,docs_url=None,redoc_url=None,openapi_url=None)
        a.state.jwt_manager=self.signer
        a.state.server_config=SimpleNamespace()
        register_handlers(a)
        app=FastAPI(redirect_slashes=False,docs_url=None,redoc_url=None,openapi_url=None)
        app.state.jwt_manager=self.signer
        app.state.server_config=SimpleNamespace()
        # This follows normal organization ownership dependency. Its handler is
        # mounted in a separate ASGI-only management app, never on the gateway.
        a.include_router(model_routes.router,prefix='/v2/model-routes',dependencies=[Depends(require_org_role(OrgRole.OWNER))])
        self.management=a
        @asynccontextmanager
        async def stream(attempt,prompt):
            d=attempt.target.active_target.decision
            assert d.actor_id==self.actor_id and d.consumer_principal_id==self.a and d.route.owner_principal_id==self.b
            assert d.route.id==self.route_id and prompt==PROMPT
            assert self.engine.pool.checkedout()==0
            self.opens+=1;self.opened_ids.append(attempt.attempt_id)
            ended=False
            async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=self.qwen.socket,retries=0),
                base_url='http://fixture-engine',timeout=12,trust_env=False,follow_redirects=False) as worker:
                async with worker.stream('POST','/v1/chat/completions',json={'model':attempt.expected_engine_model,
                    'messages':[{'role':'user','content':prompt}],'temperature':0,'max_tokens':24,'stream':True,
                    'stream_options':{'include_usage':True},'chat_template_kwargs':{'enable_thinking':False}}) as result:
                    async def pieces():
                        nonlocal ended
                        buffer=bytearray()
                        ready_text=False;total=0;frame_marker=False
                        async for block in result.aiter_raw():
                            total+=len(block)
                            if total>131072:raise RuntimeError('bounded Qwen reply exceeded')
                            buffer.extend(block)
                            while True:
                                loc=buffer.find(b'\n')
                                if loc<0:break
                                line=bytes(buffer[:loc+1]);del buffer[:loc+1]
                                marker=False
                                if line.startswith(b'data: ') and line.strip()!=b'data: [DONE]':
                                    item=json.loads(line[6:])
                                    choices=item.get('choices') or []
                                    if choices:
                                        txt=choices[0].get('delta',{}).get('content')
                                        marker=isinstance(txt,str) and bool(txt.strip())
                                    if item.get('usage') is not None:
                                        u=item['usage']; self.original_usage.append(tuple(u[k] for k in
                                            ('prompt_tokens','completion_tokens','total_tokens')))
                                frame_marker=frame_marker or marker
                                yield line
                                if line in (b'\n',b'\r\n'):
                                    if frame_marker and not ready_text:
                                        ready_text=True
                                        if not await asyncio.to_thread(self.release.wait,12):raise RuntimeError('fixture release timed out')
                                    frame_marker=False
                        if buffer:yield bytes(buffer)
                        ended=True;self.original_eof+=1
                    try:
                        yield BoundWorkerSSE(attempt.attempt_id,attempt.target,result.status_code,
                            result.headers.get('content-type',''),pieces(),lambda:ended)
                    finally:self.closed+=1
        async def no_buffered(*_):raise AssertionError('buffered transport is not allowed')
        app.include_router(create_workspace_browser_lab_router(open_session=self.factory,transport=no_buffered,
            settings=LabSettings(enabled=True,trusted_origin='https://'+self.hostname,
            models=(LabModel(self.a,self.label,'synthetic in-scope model',ENGINE,self.policy),),streaming_enabled=True),
            stream_transport=stream))
        async def observe(scope,receive,send):
            if scope.get('type')=='http':
                heads=dict(scope.get('headers',[]))
                self.requests.append((scope['scheme'],heads.get(b'host',b'').decode(),scope['path']))
            await app(scope,receive,send)
        c=uvicorn.Config(observe,host='127.0.0.1',port=19080,http='h11',lifespan='off',proxy_headers=False,
            ssl_keyfile=str(self.key),ssl_certfile=str(self.cert),ssl_ca_certs=str(self.client_cert),
            ssl_cert_reqs=ssl.CERT_REQUIRED,access_log=False,log_level='warning')
        self.server=uvicorn.Server(c)
        serving=asyncio.create_task(self.server.serve())
        try:
            for _ in range(140):
                if self.server.started:break
                if serving.done():await serving
                await asyncio.sleep(.05)
            assert self.server.started
            self.ready.set()
            await serving
        finally:await self.engine.dispose()
    def revoke(self):
        async def update(who):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.management),base_url='https://fixture-management.invalid') as h:
                res=await h.post('/v2/model-routes/'+str(self.route_id)+'/access',json={'principals':[]},headers={'X-Organization-Id':str(self.b),'Cookie':self.cookie(who)})
                return res.status_code
        async def scenario():
            pred=select(ModelRoutePrincipalLink.id).where(ModelRoutePrincipalLink.route_id==self.route_id,ModelRoutePrincipalLink.principal_id==self.a)
            async with self.factory() as independent:
                assert (await independent.exec(pred)).first() is not None
                member=await update(MEMBER)
                assert member==403,member
                assert (await independent.exec(pred)).first() is not None
                owner=await update(OWNER)
                assert owner==200,owner
                assert (await independent.exec(pred)).first() is None
                return member,owner
        return asyncio.run_coroutine_threadsafe(scenario(),self.loop).result(8)
    def stop(self):
        self.release.set()
        if hasattr(self,'server'):self.server.should_exit=True
        self.thread.join(15)
        if self.thread.is_alive():raise RuntimeError('candidate app failed to stop')
        subprocess.run(self.ctl+['-m','fast','-w','stop'],check=True,timeout=15)
        if self.problem is not None:raise self.problem
