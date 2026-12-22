"""Closed experimental boot adapter after standard GPUStack Worker registration."""
import asyncio
from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import re
import socket
import stat
from time import monotonic

from gpustack.schemas.models import ModelInstanceStateEnum as State
from gpustack_runtime.deployer.__types__ import WorkloadStatusStateEnum

from native_staged_profile import LocalMaterial, install_private_profile
from native_staged_router import RequestDrain, bind_verified_local_router
from session_ledger import require
from worker_role_runtime import ReviewedStagedPolicy
from worker_sidecar_supervisor import ReviewedProgram, fixed_stage

_LOG=logging.getLogger(__name__)
ENV="GPUSTACK_BW150_LOCAL_STAGED_WORKER_PLAN"
_HEX=re.compile("[a-f0-9]{64}\\Z")
_OCI="sha256:995e35fa45cec0a42d873d2e48acab1ef98eff4c03a67045a9813b4830f7fe77"
_ROLE="sha256:f8e32b2e989ec663481eab5d0b1bd80a5b918eb9714d9751232f9fd967a71a34"

def keys(obj,*fields):
    require(type(obj) is dict and set(obj)==set(fields),"private staged plan shape mismatch")

def digest(text):
    require(type(text) is str and _HEX.fullmatch(text),"invalid private staged digest")
    return text

def positive(text):
    require(type(text) is int and text>0,"invalid private staged identifier")
    return text

def private_json(path):
    path=Path(path)
    require(path.is_absolute() and path.parent.resolve()==path.parent
            and path.parent.stat().st_uid==os.geteuid()
            and not stat.S_IMODE(path.parent.stat().st_mode)&0o077,
            "use an operator-only staging plan directory")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        meta=os.fstat(f.fileno())
        require(stat.S_ISREG(meta.st_mode) and meta.st_uid==os.geteuid()
                and not stat.S_IMODE(meta.st_mode)&0o077 and meta.st_size<=16384,
                "invalid private staging plan")
        raw=f.read(16385)
    require(len(raw)<=16384,"oversized private staged plan")
    return json.loads(raw)

def build_material(plan,worker):
    keys(plan,"activation","execution","directories","program","runtime","request")
    require(plan["activation"]=="private-loopback-only-v1","staging explicitly disabled")
    e,p,d,r,q=(plan[k] for k in ("execution","program","directories","runtime","request"))
    keys(e,"worker_id","worker_uuid","worker_generation","model_id","revision_id",
         "execution_id","prefill_id","decode_id")
    keys(d,"source_control","sink_control","source_stage","sink_stage","plugins")
    keys(r,"image_config_digest","role_program_digest","model_fingerprint","plugin_sha256","render_gid")
    keys(p,"python","sidecar","sha256","sdk_path","native_libraries")
    keys(q,"api_key","port","layout_sha256","ready_seconds","run_seconds")
    require(e["worker_id"]==worker.worker_id() and e["worker_uuid"]==worker.worker_uuid()
            and worker.worker_ip()=="127.0.0.1" and not worker._is_embedded,
            "operator plan is not bound to this registered private Worker")
    require(r["image_config_digest"]==_OCI and r["role_program_digest"]==_ROLE
            and type(r["plugin_sha256"]) is dict and os.geteuid()==1000 and os.getegid()==1000
            and r["render_gid"]==993 and 993 in os.getgroups(),
            "runtime is not the exact reviewed nonroot BW150 candidate")
    require(e["execution_id"] and e["worker_generation"] and
            positive(e["prefill_id"])!=positive(e["decode_id"]),"invalid staged role binding")
    require(type(q["api_key"]) is str and re.fullmatch("[A-Za-z0-9_-]{32,128}",q["api_key"])
            and 1024<=positive(q["port"])<=65535 and positive(q["ready_seconds"])<=600
            and positive(q["run_seconds"])<=600,"invalid private Router lifetime")
    for path in (p["sdk_path"],*p["native_libraries"]):
        parts=Path(path)
        require(parts.is_absolute() and parts.resolve()==parts and parts.is_dir(),
                "invalid private sidecar library path")
    env=[("PYTHONPATH",p["sdk_path"])]
    if p["native_libraries"]:
        env.append(("LD_LIBRARY_PATH",":".join(p["native_libraries"])))
    program=ReviewedProgram(Path(p["python"]),Path(p["sidecar"]),digest(p["sha256"]),
                            "loopback-tcp",tuple(env),"loopback-tcp")
    program.validate()
    policy=ReviewedStagedPolicy(True,_OCI,_ROLE,digest(r["model_fingerprint"]),
        tuple((p,digest(h)) for p,h in sorted(r["plugin_sha256"].items())),
        os.geteuid(),os.getegid(),program,993)
    material=LocalMaterial(policy=policy,plugin_dir=Path(d["plugins"]),
        **{name:fixed_stage(d[name]) for name in ("source_control","sink_control","source_stage","sink_stage")},
        execution_id=e["execution_id"],model_id=positive(e["model_id"]),revision_id=positive(e["revision_id"]),
        worker_id=positive(e["worker_id"]),worker_generation=e["worker_generation"],
        source_attempt=0,sink_attempt=0)
    digest(q["layout_sha256"])
    return material,e,q

def _scope_guard():
    require({name for _,name in socket.if_nameindex()}=={"lo"},
            "default or externally reachable Worker namespace is forbidden")

async def install_after_registration(worker):
    """Called after ordinary registration and periodic status/heartbeat startup."""
    file=os.environ.get(ENV)
    if not file:
        return
    try:
        await _install_after_registration(worker,file)
    except Exception as exc:
        # Plan failure disables only this experimental workload path. The
        # ordinary Worker must keep its ready/status/watch lifecycle.
        _LOG.error("PRIVATE_STAGED_PROFILE_DISABLED error_type=%s",type(exc).__name__)

async def _install_after_registration(worker,file):
    _scope_guard()
    require(worker.worker_ip()=="127.0.0.1" and not worker._is_embedded,
            "staged runtime requires a standalone loopback Worker")
    deadline=monotonic()+120
    while True:
        try:
            plan=private_json(file)
            break
        except FileNotFoundError:
            if monotonic()>=deadline:
                raise RuntimeError("operator staging plan was not published")
            await asyncio.sleep(.2)
    material,execution,settings=build_material(plan,worker)
    manager=worker._serve_manager
    def healthy(row,status):
        return row.state is State.RUNNING and status.state is WorkloadStatusStateEnum.RUNNING
    def gone(instance,attempt):
        return manager._native_staged_local_profile.role_stopped(instance,attempt)
    drain=RequestDrain(gone)
    install_private_profile(manager,material,healthy=healthy,drained=drain.quiescent)
    worker._create_async_task(_isolated_private_router(worker,execution,settings,drain))

async def _isolated_private_router(worker,execution,settings,drain):
    try:
        await run_private_router(worker,execution,settings,drain)
    except Exception as exc:
        # Worker.start_async gathers these tasks. A failed optional Router
        # must not take ordinary Worker heartbeat/serving down with it.
        _LOG.error("PRIVATE_STAGED_ROUTER_DISABLED error_type=%s",type(exc).__name__)

_UNASSIGNED_WAIT=frozenset((State.PENDING,State.ANALYZING))
_ASSIGNED_STATES=frozenset((State.SCHEDULED,State.INITIALIZING,State.DOWNLOADING,State.STARTING,State.RUNNING))

def ready_roles(worker,execution,source,sink):
    # These read-only public DTOs classify an observation. They never issue
    # an admission; the scoped supervisors still need the active DB proof.
    all_running=True
    for row,role,key in ((source,"prefill","prefill_id"),(sink,"decode","decode_id")):
        if row is None:
            all_running=False
            continue
        require(row.id==execution[key] and row.role==role
                and row.pd_revision_id==execution["revision_id"] and row.model_id==execution["model_id"]
                and row.group_id==f"{execution['model_id']}-{execution['execution_id']}"
                and (row.restart_count or 0)==0 and row.draining_since is None,
                "staged role identity changed")
        if row.worker_id is None:
            require(row.state in _UNASSIGNED_WAIT,"invalid unassigned staged role state")
            all_running=False
            continue
        require(row.worker_id==worker.worker_id(),"staged role assigned to another Worker")
        require(row.state in _ASSIGNED_STATES,"staged role state is not eligible")
        if row.state is State.RUNNING:
            require(row.worker_ip=="127.0.0.1","not a verified loopback staged Worker role")
        else:
            all_running=False
    return all_running

async def run_private_router(worker,execution,settings,drain):
    # Queried through the authenticated Worker; the file never supplies peer addresses.
    _scope_guard()
    api=worker.clientset().model_instances
    deadline=monotonic()+settings["ready_seconds"]
    async def get(i):
        from gpustack.api.exceptions import NotFoundException
        try:
            return await asyncio.to_thread(api.get,id=i,use_cache=False)
        except NotFoundException:
            return None
    p,d=tuple(execution[k] for k in ("prefill_id","decode_id"))
    while monotonic()<deadline:
        source,sink=await asyncio.gather(get(p),get(d))
        if ready_roles(worker,execution,source,sink):
            break
        await asyncio.sleep(.25)
    else:
        raise RuntimeError("staged roles did not become ready via standard Worker")
    from dlrouter.api.app import create_app
    from dlrouter.config import RouterConfig
    from dlrouter.constants import BackendType, ServingStrategy
    import uvicorn
    profile=worker._serve_manager._native_staged_local_profile
    backend,coordinator=bind_verified_local_router(profile,source,sink,settings["layout_sha256"],drain=drain)
    kwargs={"prefill_urls":f"http://127.0.0.1:{source.port}",
            "decode_urls":f"http://127.0.0.1:{sink.port}","models":source.model_name}
    require(settings["port"] not in (source.port,sink.port),"private Router port overlaps a model role")
    app=create_app(RouterConfig(backend_type=BackendType.VLLM,serving_strategy=ServingStrategy.DISTSERVE,
                   backend_config=kwargs,api_keys=[settings["api_key"]],cache_status=False),backend_override=backend)
    class WorkerHostedRouter(uvicorn.Server):
        @contextmanager
        def capture_signals(self):
            # The real Worker owns process signal handlers and shutdown.
            yield
    runner=WorkerHostedRouter(uvicorn.Config(app,host="127.0.0.1",port=settings["port"],access_log=False))
    async def reap():
        deadline=monotonic()+settings["run_seconds"]
        while not runner.should_exit and monotonic()<deadline:
            coordinator.reap()
            await asyncio.sleep(.1)
        runner.should_exit=True
    lifetime=asyncio.create_task(reap())
    try:
        await runner.serve()
    finally:
        lifetime.cancel()
        await asyncio.gather(lifetime,return_exceptions=True)
        pending=coordinator.close()
        if pending:
            _LOG.warning("PRIVATE_STAGED_ROUTER_WAITING_FOR_MODEL_DRAIN attempts=%d",len(pending))
