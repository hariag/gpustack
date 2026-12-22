"""Source-extracted prepare-method contract test, no network or model I/O."""
import ast
import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

def node(file, kind, name):
    return next(x for x in ast.parse(Path(file).read_text()).body
                if isinstance(x, kind) and x.name == name)

src=node("gpustack/worker/workspace_remote_prepare.py",ast.ClassDef,"WorkerWorkspaceRemotePrepare")
method=next(x for x in src.body if isinstance(x,ast.AsyncFunctionDef) and x.name=="prepare")
error=node("gpustack/worker/workspace_remote_prepare.py",ast.ClassDef,"RemotePrepareUnavailable")
name=globals()
name["WorkspaceProxyTarget"] = lambda *args: tuple(args)
name["PreparedWorkerCall"] = lambda *args: args
name["WorkspacePrepareFrame"] = object
name["ModelInstanceEndpoint"] = object
name["aiohttp"] = SimpleNamespace(ClientSession=object)
blob=compile(ast.Module(body=[error,method],type_ignores=[]),"exact Worker prepare method","exec")
exec(blob,name)

class Gate:
    def __init__(self): self.claims=[]
    async def observe_candidate_launch(self,endpoint,*,expected,attempt_id): return (1,123)
    def remember(self, claim): self.claims.append(claim); return True

async def contract(max_tokens, input_tokens):
    gate=Gate()
    engine_calls=[]
    async def engine(client,path,body):
        engine_calls.append((path,body))
        return {"prompt":"rendered"} if path=="/apply-template" else {"tokens":list(range(input_tokens))}
    actor=SimpleNamespace(_enabled=True,_target=(1,2,3,0),_gate=gate,_engine=engine,_model_alias="synthetic")
    bound=SimpleNamespace(model_id=1,instance_id=2,worker_id=3,restart_count=0,
        operation=uuid4(),attempt=uuid4(),messages=[SimpleNamespace(model_dump=lambda:{"role":"user","content":"Say Hello."})],
        max_tokens=max_tokens)
    try:
        result=await name["prepare"](actor,bound,object(),client=None)
    except name["RemotePrepareUnavailable"]:
        return None,engine_calls,len(gate.claims)
    return result,engine_calls,len(gate.claims)

async def main():
    a,ea,ga=await contract(5,15)
    b,eb,gb=await contract(64,15)
    assert a and b and ea==eb and ga==gb==1
    pa,pb=json.loads(a["payload"]),json.loads(b["payload"])
    assert pa.pop("max_tokens")==5 and pb.pop("max_tokens")==64 and pa==pb
    c,ec,gc=await contract(64,1000)
    assert c is None and len(ec)==2 and gc==0
    print("OFFLINE_PREPARE_CONTRACT earlier_short_and_browser_cap_both_admitted_with_fixture_15=yes same_render_and_tokenize_inputs=yes over_context_fail_closed=yes real_worker_not_executed=yes")

asyncio.run(main())
