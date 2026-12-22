import asyncio, json, os, time, urllib.request, urllib.parse, urllib.error, http.cookiejar
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession
from gpustack.schemas.models import (Model, ModelInstance, ModelInstanceStateEnum,
    DisaggregationSpec, RoleSpec, PDRevisionState, ComputedResourceClaim)
from gpustack.schemas.model_revisions import ModelRevision
from gpustack.schemas.workers import Worker, WorkerStatus, WorkerStatusStored, WorkerStateEnum
from gpustack.schemas.deeplink_inventory import REGISTER_HEADER,PROTOCOL,CAPABILITY_HEADER,SEQUENCE_HEADER
from gpustack.server.model_revisions import deployment_spec
from gpustack.server.pd.deeplink_reservation_seal import seal_native_bw150_placement
from gpustack.client import ClientSet
from gpustack.api.exceptions import ConflictException
from hack.deeplink.test_bw150_native_inventory import sample,device
from hack.deeplink.test_bw150_local_pd import local_spec,fixtures
from hack.deeplink.test_bw150_native_launch import setup
uri="postgresql+asyncpg://qa_local@127.0.0.1:55432/native_http_fixture"
base="http://127.0.0.1:55659"
admin=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
plain=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def req(path, value=None, method=None, headers=None, form=False, token=None, adm=False):
 headers=dict(headers or {})
 if token:headers["Authorization"]="Bearer "+token
 data=None
 if value is not None:
  data=(urllib.parse.urlencode(value) if form else json.dumps(value)).encode()
  headers["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
 try:
  with (admin if adm else plain).open(urllib.request.Request(base+path,data,headers,method=method),timeout=8) as r:
   raw=r.read()
   return r.status,json.loads(raw) if raw and raw.startswith((b"{",b"[")) else {}
 except urllib.error.HTTPError as exc:
  raw=exc.read()
  return exc.code,json.loads(raw) if raw and raw.startswith(b"{") else {}
 except OSError: return 0,{}
def need(code,row,want):
 assert code in want, (code,row.get("message","") if isinstance(row,dict) else "")
 return row
def register(cluster_token,cluster_id,ordinal):
 payload=dict(name="dot-fixture-worker-"+str(ordinal),worker_uuid="dot-fixture-worker-"+str(ordinal),hostname="fixture-"+str(ordinal),ip="127.0.0."+str(2+ordinal),ifname="lo",port=54670+ordinal,cluster_id=cluster_id,status=WorkerStatus.get_default_status().model_dump(mode="json"))
 return need(*req("/v2/workers",payload,"POST",headers={REGISTER_HEADER:PROTOCOL},token=cluster_token),want=(200,201))
async def persist(wid):
 e=create_async_engine(uri)
 async with AsyncSession(e,expire_on_commit=False) as s:
  w=await Worker.one_by_id(s,wid,for_update=True,refresh=True)
  assert w.state==WorkerStateEnum.READY and w.status.native_bw150_inventory is not None
  spec=local_spec()
  model=Model(**{**spec,"disaggregation":DisaggregationSpec.model_validate(spec["disaggregation"])},cluster_id=w.cluster_id,owner_principal_id=w.owner_principal_id,replicas=1,distributed_inference_across_workers=False,cpu_offloading=False,roles=[RoleSpec(name="prefill"),RoleSpec(name="decode")])
  s.add(model);await s.flush()
  plan={"mode":"vllm-nixl","topology":"pd","router":"fixture","catalog_digest":"fixture","mode_spec":{"name":"vllm-nixl","roles":{"prefill":{},"decode":{}}},"roles":{role:{"backend":"vLLM","image_name":"review.invalid/engine:fixture","command_source":"backend_version"} for role in ("prefill","decode")}}
  rev=ModelRevision(model_id=model.id,revision=1,spec=deployment_spec(model),plan=plan)
  s.add(rev);await s.flush()
  model.pd_revision_state=PDRevisionState(target_revision_id=rev.id,execution_id="fixture-1")
  rows=[]
  for i,role in enumerate(("prefill","decode")):
   row=ModelInstance(name="dot-fixture-"+role,model_id=model.id,model_name=model.name,source=model.source,huggingface_repo_id=model.huggingface_repo_id,worker_id=w.id,worker_name=w.name,cluster_id=w.cluster_id,owner_principal_id=w.owner_principal_id,role=role,group_id=f"{model.id}-fixture-1",pd_revision_id=rev.id,state=ModelInstanceStateEnum.SCHEDULED,gpu_indexes=[i],computed_resource_claim=ComputedResourceClaim(vram={i:1<<30}))
   s.add(row);rows.append(row)
  await s.flush()
  await seal_native_bw150_placement(s,model,rows)
  ids=[x.id for x in rows];await s.commit()
 await e.dispose()
 return ids
async def assert_and_publish_model_path(id, port, state):
 e=create_async_engine(uri)
 async with AsyncSession(e,expire_on_commit=False) as session:
  row=await ModelInstance.one_by_id(session,id,for_update=True,refresh=True)
  assert row.port==port,(row.port,port,row.state)
  assert row.ports==list(range(port,port+4)),row.ports
  assert set(row.named_ports)=={"kv_side_channel","deeplink_lmcache","deeplink_lmcache_http"}
  row.resolved_path="/state/local-model"
  row.state=state
  await session.commit()
 await e.dispose()

def publish_ports(id, port, wt):
 current=need(*req(f"/v2/model-instances/{id}",token=wt),want=(200,))
 data=dict(source=current["source"],name=current["name"],model_name=current["model_name"],huggingface_repo_id=current["huggingface_repo_id"],state="initializing",port=port,ports=list(range(port,port+4)),named_ports={
     "kv_side_channel":{"base":port+1,"count":1},
     "deeplink_lmcache":{"base":port+2,"count":1},
     "deeplink_lmcache_http":{"base":port+3,"count":1},
 })
 code,row=req(f"/v2/model-instances/{id}",data,"PUT",token=wt)
 assert code==200,(code,row.get("message"),row.get("detail"))

def main():
 for _ in range(100):
  if req("/readyz")[0]==200:break
  time.sleep(2)
 else: raise RuntimeError("server not ready")
 for _ in range(30):
  if req("/auth/login",dict(username="admin",password=os.environ["GPUSTACK_BOOTSTRAP_PASSWORD"]),"POST",form=True,adm=True)[0]==200:break
  time.sleep(2)
 else: raise RuntimeError("login not ready")
 c=need(*req("/v2/clusters",dict(name="dot-synthetic-bw150-proof",provider="Docker",server_url=base),"POST",adm=True),want=(200,201))
 tok=need(*req(f"/v2/clusters/{c['id']}/registration-token",adm=True),want=(200,))
 token=tok.get("token") or tok.get("registration_token")
 w=register(token,c["id"],1);other=register(token,c["id"],2)
 assert w["token"] and other["token"] and w["native_inventory_capability"]
 inv=sample()
 status=WorkerStatus(gpu_devices=[device(),device(1)],native_bw150_inventory=inv)
 body=WorkerStatusStored(hostname="fixture-1",ip="127.0.0.3",ifname="lo",port=54671,worker_uuid=w["worker_uuid"],status=status).model_dump(mode="json")
 need(*req("/v2/worker-status",body,"POST",headers={CAPABILITY_HEADER:w["native_inventory_capability"],SEQUENCE_HEADER:"1"},token=w["token"]),want=(204,))
 print("AUTHENTIC_REGISTRATION_AND_SYNTHETIC_NATIVE_STATUS_PASS",flush=True)
 ids=asyncio.run(persist(w["id"]))
 for id in ids:
  path=f"/v2/model-instances/{id}/native-bw150-proof"
  code,row=req(path,token=w["token"])
  assert code==200,(code,row.get("message"))
  assert row["prefill_instance_id"]==ids[0] and row["decode_instance_id"]==ids[1]
  assert row["pair"]["prefill"]["device"]["gpu_index"]==0
  assert row["pair"]["decode"]["device"]["gpu_index"]==1
  assert req(path,token=other["token"])[0] in (403,404)
  assert req(path,adm=True)[0] in (403,404)
  assert req(path)[0] in (401,403,404)
  assert req(f"/v2/model-instances/{id}/pd-execution-config",token=w["token"])[0]==409
  print("REAL_ASSIGNED_WORKER_PROOF_AND_UNASSIGNED_DENY",id,flush=True)
 client=ClientSet(base_url=base,headers={"Authorization":"Bearer "+w["token"]})
 model_instances=client.model_instances
 first,second=ids
 pending=model_instances.prepare_native_bw150_v1(first,0)
 assert pending.role=="prefill" and pending.model_instance_id==first
 assert list(pending.named_port_bands)==["kv_side_channel","deeplink_lmcache","deeplink_lmcache_http"]
 for id in ids:
  for stage in ("prepare","start"):
   path=f"/v2/model-instances/{id}/native-bw150/v1/{stage}?restart_count=0"
   assert req(path,token=other["token"])[0] in (403,404)
   assert req(path,adm=True)[0] in (403,404)
   assert req(path)[0] in (401,403,404)
 assert req(f"/v2/model-instances/{first}/native-bw150/v1/start?restart_count=0",token=w["token"])[0]==409
 assert req(f"/v2/model-instances/{first}/native-bw150/v1/prepare?restart_count=1",token=w["token"])[0]==409
 publish_ports(first,30500,w["token"])
 still_prepared=model_instances.prepare_native_bw150_v1(second,0)
 assert still_prepared.role=="decode"
 print("HTTP_PREPARE_WITH_PEER_INITIALIZING_OR_DOWNLOADING_PASS",flush=True)
 assert req(f"/v2/model-instances/{first}/native-bw150/v1/start?restart_count=0",token=w["token"])[0]==409
 Path("/state/local-model").mkdir(exist_ok=True)
 asyncio.run(assert_and_publish_model_path(first,30500,ModelInstanceStateEnum.STARTING))
 ready=model_instances.read_native_bw150_start_v1(first,0)
 assert ready.inputs.role_binding.role=="prefill"
 assert ready.inputs.ports.api==30500 and ready.inputs.ports.lmcache_http==30503
 assert ready.resolved_model_path=="/state/local-model"
 assert ready.restart_count==0
 assert req(f"/v2/model-instances/{first}/native-bw150/v1/prepare?restart_count=0",token=w["token"])[0]==409
 publish_ports(second,30600,w["token"])
 asyncio.run(assert_and_publish_model_path(first,30500,ModelInstanceStateEnum.RUNNING))
 asyncio.run(assert_and_publish_model_path(second,30600,ModelInstanceStateEnum.STARTING))
 ready2=model_instances.read_native_bw150_start_v1(second,0)
 assert ready2.inputs.role_binding.role=="decode"
 assert ready2.inputs.ports.api==30600 and ready2.inputs.ports.nixl==30601
 assert ready2.resolved_model_path==ready.resolved_model_path
 assert req(f"/v2/model-instances/{second}/native-bw150/v1/start?restart_count=1",token=w["token"])[0]==409
 assert req(f"/v2/model-instances/{second}/pd-execution-config",token=w["token"])[0]==409
 print("HTTP_ASSIGNED_CLIENT_PERSISTED_PORTS_AND_BOTH_START_ORDERS_PASS",flush=True)
 print("HTTP_UNASSIGNED_ADMIN_ANONYMOUS_WRONG_STAGE_ATTEMPT_AND_GENERIC_DENIED",flush=True)
 print("NATIVE_HTTP_PROOF_FIXTURE_PASS",flush=True)
 from native_http_cpu import exercise
 asyncio.run(assert_and_publish_model_path(first,30500,ModelInstanceStateEnum.STARTING))
 exercise(base,ids,w["token"],other["token"])
if __name__=="__main__":main()
