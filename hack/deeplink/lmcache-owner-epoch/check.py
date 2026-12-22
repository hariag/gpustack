import http.client,json,pathlib,re,socket,time
out=pathlib.Path('/out')
gate=out/'gate'
P=(16756,16766); D=16758; L=(16757,16767)
paths=[out/'lmcache-0.log',out/'lmcache-1.log']
def done(f, t=26):
    e=time.monotonic()+t
    while time.monotonic()<e:
        if (v:=f()):return v
        time.sleep(.08)
    raise AssertionError(('timeout',f,sorted(p.name for p in gate.iterdir())))
def receipt(tag,i,k):
    p=gate/(f'{tag}.{i}.{k}')
    return json.loads(done(lambda:p.exists() and p.read_text()))
def no(tag,i,k):
    assert not (gate/(f'{tag}.{i}.{k}')).exists(),(tag,i,k)
def log(i):return paths[i].read_text(errors='replace')
def offset():return [len(log(i)) for i in (0,1)]
def reads(i,off):return re.findall(r'Retrieved (\d+) tokens', log(i)[off[i]:])
def prompt(k):return (f'Cold fixture {k} Synthetic public fixture for model cache behavior. ')*60+'\nQuestion: 2+2? Answer:'
def req(port,path,obj=None,finish=True):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=40)
    c.request('GET' if obj is None else 'POST',path,None if obj is None else json.dumps(obj),{'Content-Type':'application/json'})
    return response(c,path=='/metrics') if finish else c
def response(c,text=False):
    r=c.getresponse(); b=r.read(); c.close()
    assert r.status==200,(r.status,b[:500])
    return b.decode() if text else json.loads(b)
def complete(port,k,n=8,kv=None,finish=True):
    d=dict(model='dot-combined',prompt=prompt(k),temperature=0,max_tokens=n,return_token_ids=True)
    if kv is not None:d['kv_transfer_params']=kv
    return req(port,'/v1/completions',d,finish)
def comp(r):
    x=r['choices'][0];return x['token_ids'],x['text'],x['finish_reason'],r['usage']['prompt_tokens']
def cancel(c):
    c.sock.shutdown(socket.SHUT_RDWR);c.close()
def clear(i):
    assert req(L[i],'/cache/clear',{'tier':'l1','force':False})['status']=='ok'
def seed(k,i):
    off=len(log(i))
    complete(P[i],k,1)
    done(lambda:'Stored 512 of 512' in log(i)[off:])
def metrics():
    m={}
    for line in req(D,'/metrics').splitlines():
        if not line or line.startswith('#'):continue
        k,v=line.split()[:2]
        if 'nixl_bytes_transferred_sum' in k or 'nixl_num_failed_transfers_total' in k or 'source="external_kv_transfer"' in k:m[k]=float(v)
    return m
def delta(m):
    return {k:v-m.get(k,0) for k,v in metrics().items()}
def probes(k,tag):
    kv=dict(do_remote_decode=True,do_remote_prefill=False,dot_lease_tag=tag)
    cs=[complete(port,k,1,kv,False) for port in P]
    rr=[receipt(tag,i,'pinned') for i in (0,1)]
    for i in (0,1):no(tag,i,'admitted');no(tag,i,'claimed')
    return cs,rr
def cancelled(c,tag,rr,i):
    cancel(c)
    assert receipt(tag,i,'cancelled')['internal_request_id']==rr[i]['internal_request_id']
    if rr[i]['tokens']:
        assert receipt(tag,i,'released')['tokens']==rr[i]['tokens']
    no(tag,i,'admitted')
    no(tag,i,'claimed')
def route(k,tag,want):
    before=metrics(); off=offset()
    cs,rr=probes(k,tag)
    assert [r['tokens'] for r in rr]==want
    selected=max(range(2),key=lambda i:(rr[i]['tokens'],-i))
    assert rr[selected]['tokens']==512
    other=1-selected
    clear(selected)
    cancelled(cs[other],tag,rr,other)
    assert metrics()==before
    (gate/(f'{tag}.{selected}.admit')).touch()
    p=response(cs[selected])
    admit=receipt(tag,selected,'admitted')
    data=p['kv_transfer_params']; rid=rr[selected]['internal_request_id']
    assert admit['internal_request_id']==rid and data['remote_request_id']==rid and rid.startswith(p['id']+'-'),(p,rr,admit)
    assert data['remote_block_ids'] and data['do_remote_prefill']
    assert reads(selected,off)==['512'] and rid in log(selected)[off[selected]:] and not reads(other,off)
    d=complete(D,k,8,data)
    assert comp(d)==bas[k]
    diff=done(lambda:(m if any('nixl_bytes_transferred_sum' in r and v>0 for r,v in m.items()) and any('source="external_kv_transfer"' in r and v==bas[k][3] for r,v in m.items()) else None) if (m:=delta(before)) else None)
    assert all(v==0 for r,v in diff.items() if 'failed' in r),diff
    no(tag,other,'admitted')
    print('PRE_ADMISSION_ROUTE',tag,want,'winner',selected,'native',rid,'decode',d['id'],'metrics',diff,flush=True)
    return selected


import os,signal,subprocess,uuid
def epoch(i):
    return (gate/f'owner.{i}.epoch').read_text().strip()
def mark_epoch(i):
    q=gate/f'owner.{i}.epoch.new'
    q.write_text(uuid.uuid4().hex)
    q.replace(gate/f'owner.{i}.epoch')
def grant(i, text):
    q=gate/f'deadline.{i}.admit.new'
    q.write_text(text)
    q.replace(gate/f'deadline.{i}.admit')
base=comp(complete(D,'restartFixture'))
seed('restartFixture',0); seed('restartFixture',1)
off=offset(); before=metrics()
cs,rr=probes('restartFixture','deadline')
assert [r['tokens'] for r in rr]==[512,512] and all(r['epoch'] for r in rr),rr
def reachable():
    try:
        with socket.create_connection(('127.0.0.1',16755),.1):return True
    except OSError:return False
grant(0,rr[0]['epoch'])
assert receipt('deadline',0,'admitted')['internal_request_id']==rr[0]['internal_request_id']
old=int(os.environ['LMCACHE0_PID'])
mark_epoch(0)  # Supervisor fences old generation *before* starting drain/restart.
os.kill(old,signal.SIGTERM)
done(lambda:not reachable(),t=9)
with (out/'lmcache-0-restarted.log').open('w') as f:
    daemon=subprocess.Popen(['lmcache','server','--l1-size-gb','1','--eviction-policy','LRU','--max-workers','4','--port','16755','--http-port','16757'],stdout=f,stderr=f,env={**os.environ,'DOT_DAEMON_EPOCH':epoch(0)})
    try:
        done(reachable,t=22)
        assert daemon.pid!=old
        done(lambda: 'Application startup complete' in (out/'lmcache-0-restarted.log').read_text(),t=15)
        (gate/'deadline.0.allow_retrieve').touch()
        assert cs[0].sock is not None
        cs[0].sock.settimeout(14)
        r=cs[0].getresponse(); raw=r.read(); cs[0].close()
        assert r.status==500,(r.status,raw[:800])
        marker='DOT_DAEMON_RETRIEVE_EPOCH_REJECT '+rr[0]['internal_request_id']
        done(lambda:marker in (out/'lmcache-0-restarted.log').read_text(),t=4)
        print('STALE_ALREADY_ADMITTED_RETRIEVE_RPC_REJECTED',rr[0]['internal_request_id'],r.status,flush=True)
        assert metrics()==before
        valid=[i for i in range(2) if rr[i]['epoch']==epoch(i)]
        assert valid==[1]
        grant(1,rr[1]['epoch'])
        p=response(cs[1]);data=p['kv_transfer_params'];rid=rr[1]['internal_request_id']
        assert receipt('deadline',1,'admitted')['internal_request_id']==data['remote_request_id']==rid
        assert reads(1,off)==['512'] and rid in log(1)[off[1]:]
        assert not re.search(r'Retrieved [1-9][0-9]* tokens',(out/'lmcache-0-restarted.log').read_text())
        d=complete(D,'restartFixture',8,data)
        assert comp(d)==base
        diff=done(lambda:(m if any('nixl_bytes_transferred_sum' in r and v>0 for r,v in m.items()) and any('source="external_kv_transfer"' in r and v==base[3] for r,v in m.items()) else None) if (m:=delta(before)) else None)
        assert all(v==0 for r,v in diff.items() if 'failed' in r),diff
        
        print('UNCHANGED_OWNER_SAME_REQUEST_RETRIEVE_512_DECODE_MATCH',rid,d['id'],diff,flush=True)
    finally:
        daemon.terminate()
        try:daemon.wait(timeout=7)
        except subprocess.TimeoutExpired:daemon.kill();daemon.wait()
