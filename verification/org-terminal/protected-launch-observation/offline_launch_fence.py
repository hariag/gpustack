import ast
import asyncio
from dataclasses import dataclass, field, replace
import json
from pathlib import Path
import subprocess
import sys
import textwrap
from typing import Optional
from uuid import UUID, uuid4

import psutil

def exact(path, names):
    body=[node for node in ast.parse(Path(path).read_text()).body
          if getattr(node,"name",None) in names]
    assert {node.name for node in body} == names
    exec(compile(ast.Module(body=body,type_ignores=[]),path,"exec"),globals())

exact("gpustack/utils/model_instance_workers.py", {"ModelInstanceEndpoint"})
exact("gpustack/worker/workspace_proxy_fence.py", {"WorkspaceProxyFence", "WorkspaceProxyTarget"})
real_proxy=next(node for node in ast.parse(Path("gpustack/worker/workspace_protected_proxy.py").read_text()).body
                if getattr(node,"name",None)=="WorkspaceProtectedProxy")
method=next(node for node in real_proxy.body if getattr(node,"name",None)=="observe_candidate_launch")
from typing import Hashable
exec(compile(ast.Module(body=[method],type_ignores=[]),"exact prepare gate","exec"),globals())
observer_lines=Path(sys.argv[1]).read_text().splitlines(keepends=True)
observer=textwrap.dedent("".join(observer_lines[:-1]))
exec(compile(observer,"exact fixture listener observer","exec"),globals())

child_program="""
import socket, sys
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0)); sock.listen()
    print(sock.getsockname()[1],flush=True)
    assert sys.stdin.readline().strip()=='close'
print('closed',flush=True)
assert sys.stdin.readline().strip()=='exit'
"""
expected=WorkspaceProxyTarget(9,7,2,0)
fault={"after_observations":0}
proc=subprocess.Popen([sys.executable,"-c",child_program],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
async def verify():
    global port
    try:
        port=int(proc.stdout.readline())
        ep=ModelInstanceEndpoint(9,7,2,port,restart_count=0)
        fence=WorkspaceProxyFence(expected,enabled=True)
        token=uuid4()
        from types import SimpleNamespace
        instance=SimpleNamespace(_fence=fence,_observe=observe)
        assert fence.fence(ep,expected=expected,attempt_id=token)
        for invalid in (replace(ep,component="pd"),replace(ep,dp_rank=0),replace(ep,restart_count=None),replace(ep,restart_count=1)):
            assert not fence.fence(invalid,expected=expected,attempt_id=token)
            assert await observe_candidate_launch(instance,invalid,expected=expected,attempt_id=token) is None
        observed=await observe_candidate_launch(instance,ep,expected=expected,attempt_id=token)
        assert observed and observed[0]==proc.pid
        proc.stdin.write("close\n");proc.stdin.flush()
        assert proc.stdout.readline().strip()=="closed"
        assert proc.poll() is None
        assert fence.fence(ep,expected=expected,attempt_id=token)
        assert await observe_candidate_launch(instance,ep,expected=expected,attempt_id=token) is None
        proc.stdin.write("exit\n");proc.stdin.flush()
        assert proc.wait(timeout=5)==0
        assert await observe_candidate_launch(instance,ep,expected=expected,attempt_id=token) is None
    finally:
        if proc.poll() is None: proc.kill(); proc.wait(timeout=5)

asyncio.run(verify())
print("OFFLINE_FENCE_DIAG exact_fixture_tuple_pass=yes malformed_endpoint_rejected=yes live_process_with_listener_pass=yes live_process_without_listener_no_launch=yes exited_process_no_launch=yes historical_cause_not_asserted=yes")
