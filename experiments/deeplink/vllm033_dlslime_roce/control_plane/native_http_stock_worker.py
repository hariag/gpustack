"""Optional separate stock Worker process probe, only inside the offline fixture."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

from gpustack.config.registration import read_worker_token
from gpustack.client.generated_http_client import default_versioned_prefix


def exercise_stock_worker(base, registration_token, check, synthetic_roles):
    state = Path("/state/stock-worker")
    state.mkdir(mode=0o700)
    port = 55661
    env = {**os.environ,"GPUSTACK_TOKEN":registration_token}
    env.pop("GPUSTACK_BOOTSTRAP_PASSWORD",None)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def worker_http(path,token=None):
        headers = {"Authorization":"Bearer "+token} if token else {}
        try:
            with opener.open(urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",headers=headers),timeout=2) as reply:
                return reply.status
        except urllib.error.HTTPError as exc:
            return exc.code
        except OSError:
            return 0
    with (state/"worker.log").open("w") as output:
        child = subprocess.Popen([
            sys.executable,"-m","gpustack.main","start","--server-url",base,
            "--worker-name","dot-stock-cpu-worker","--worker-ip","127.0.0.1","--worker-ifname","lo",
            "--worker-port",str(port),"--api-port",str(port),"--advertise-address","127.0.0.1",
            "--gateway-mode","disabled","--disable-worker-metrics","--disable-metrics",
            "--disable-tracing","--disable-update-check","--proxy-mode","worker","--data-dir",str(state),
        ],env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,start_new_session=True)
    try:
        deadline = time.monotonic()+65
        while time.monotonic()<deadline:
            if child.poll() is not None:
                raise RuntimeError("stock Worker exited before registration/API ready")
            if worker_http("/healthz") == 200:
                token = read_worker_token(str(state))
                if token:
                    break
            time.sleep(0.5)
        else:
            raise RuntimeError("stock Worker startup exceeded deadline")
        assert token and token != registration_token
        path = default_versioned_prefix+"/config"
        assert worker_http(path,token)==200
        assert worker_http(path) in (401,403)
        for i in synthetic_roles:
            status,_=check(f"/v2/model-instances/{i}/native-bw150/v1/start?restart_count=0",token=token)
            assert status in (403,404),status
        print("STOCK_CPU_WORKER_AUTHENTIC_LOCAL_API_AND_UNASSIGNED_NATIVE_DENIAL_PASS",flush=True)
    finally:
        if child.poll() is None:
            os.killpg(child.pid,signal.SIGTERM)
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid,signal.SIGKILL)
                child.wait(timeout=3)
        assert worker_http("/healthz")==0
