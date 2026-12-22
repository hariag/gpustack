import hashlib, importlib.metadata, os, pathlib, secrets, shutil, subprocess, sys, tempfile, time, zipfile
root=pathlib.Path(tempfile.mkdtemp(prefix="lmcache-clean-epoch.",dir="/tmp"))
root.chmod(0o700)
wheel=pathlib.Path("/official/lmcache-0.5.8-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl")
assert hashlib.sha256(wheel.read_bytes()).hexdigest()=="4ec775bda3a8c5f1f5b1ef0bbc441b666db86b57c3c2a7bcba47a4f6550b07cd"
assert not any(p.name.startswith(("nvidia","dri","kfd","infiniband")) for p in pathlib.Path("/dev").iterdir())
site=root/"pkg"
with zipfile.ZipFile(wheel) as z:
 z.extractall(site)
sys.path.insert(0,str(site))
os.environ["XDG_CACHE_HOME"]="/tmp/lmc-cache"
os.environ["NUMBA_CACHE_DIR"]="/tmp"
os.environ["PYTHONDONTWRITEBYTECODE"]="1"
from lmcache.v1.client.transport.zmq_impl import create_request_client
from lmcache.v1.common.custom_types import IPCCacheServerKey
from lmcache.v1.common.token_codec import pack_token_ids
assert importlib.metadata.version("lmcache")=="0.5.8"
address="tcp://127.0.0.1:18461"
clients=[]; children=[]
secrets_seen=[]
def start(n,key):
 path=root/("epoch-"+str(n)+".key")
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,"w") as f: f.write(key+"\n")
 env={**os.environ,"PYTHONPATH":str(site),"LMCACHE_API_KEY_FILE":str(path),"HOME":"/tmp"}
 env.pop("LMCACHE_API_KEY",None)
 log=root/("server-"+str(n)+".log")
 with log.open("wb") as l:
  p=subprocess.Popen([sys.executable,"-c","from lmcache.cli.main import main; main()",
    "server","--host","127.0.0.1","--port","18461","--http-host","127.0.0.1","--http-port","18462",
    "--transport","zmq","--l1-size-gb","0.25","--eviction-policy","LRU","--no-l1-use-lazy","--max-workers","1"],stdout=l,stderr=l,env=env)
 children.append(p)
 client=create_request_client(address,api_key=key)
 clients.append(client)
 deadline=time.monotonic()+34
 while time.monotonic()<deadline:
  if p.poll() is not None:
   print("CLEAN_NATIVE_DAEMON_CPU_START_EXIT",p.returncode,flush=True)
   for line in log.read_text(errors="replace").splitlines():
    if any(k in line for k in ("RuntimeError","ValueError","ModuleNotFoundError","unrecognized arguments","Error:")) and not any(x in line for x in secrets_seen):
     print(line[:240],flush=True)
   raise SystemExit(3)
  try:
   if client.ping(None).result(.8) is True: return p,client,log
  except Exception:
   time.sleep(.2)
 raise AssertionError("actual LMCache native daemon never became ready")
def key_for(request_id):
 return IPCCacheServerKey(model_name="cpu-proof-only",world_size=1,worker_id=None,
    token_bytes=pack_token_ids(list(range(256))),start=0,end=256,request_id=request_id,
    cache_salt="isolated-epoch-proof")
def lookup(client, request_id):
 client.lookup(key_for(request_id),1).result(3)
 for _ in range(10):
  n=client.query_prefetch_status(request_id).result(3)
  if n is not None: return n
  time.sleep(.05)
 raise AssertionError("real empty-cache status never completed")
try:
 a,b=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
 secrets_seen.extend((a,b))
 old,first,log1=start(1,a)
 txn=secrets.token_hex(16)
 assert lookup(first,txn)==0
 first.close()
 clients.remove(first)
 old.terminate()
 old.wait(timeout=8)
 assert old.poll() is not None
 new,second,log2=start(2,b)
 stale=create_request_client(address,api_key=a)
 clients.append(stale)
 try:
  stale.ping(None).result(3)
 except Exception as e:
  assert type(e).__name__ not in {"TimeoutError","LMCacheTimeoutError"}, type(e).__name__
  print("OLD_NATIVE_KEY_REJECTED_ON_FRESH_DAEMON",type(e).__name__,flush=True)
 else: raise AssertionError("rotated daemon accepted old key")
 try:
  stale.lookup(key_for(txn),1).result(3)
 except PermissionError:
  print("OLD_NATIVE_KEY_CANNOT_START_SAME_REQUEST_LOOKUP",flush=True)
 else:
  raise AssertionError("old key started same request lookup")
 orphan=second.query_prefetch_status(txn).result(3)
 assert orphan == 0
 print("FRESH_DAEMON_PREVIOUS_REQUEST_STATUS_ZERO",flush=True)
 assert lookup(second,txn)==0
 print("REAL_CLEAN_LMCACHE_058_ZMQ_FRESH_KEY_OK_PREVIOUS_REQUEST_STATUS_ZERO_EMPTY_LOOKUP_0_NO_GPU",flush=True)
 assert not any(value in (log1.read_text(errors="replace")+log2.read_text(errors="replace")) for value in secrets_seen)
finally:
 for c in reversed(clients): c.close()
 for p in reversed(children):
  if p.poll() is None:
   p.terminate()
   try: p.wait(timeout=8)
   except subprocess.TimeoutExpired: p.kill(); p.wait(timeout=4)
 shutil.rmtree(root)
