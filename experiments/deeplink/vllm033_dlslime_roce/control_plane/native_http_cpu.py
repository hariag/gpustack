"""Run only in the offline, synthetic GPUStack native role HTTP/PG fixture."""
from dataclasses import asdict
from hashlib import sha256, shake_256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from uuid import uuid4
import json
import socket
import urllib.error
import urllib.request

from session_ledger import (
    Bound, Offer, Phase, Quiescence, Role, Stop, TransportLedger, Worker, canonical,
)

def read_assignment(server, role, instance, restart, token):
    if not token:
        raise PermissionError
    request = urllib.request.Request(
        f"{server}/v2/model-instances/{instance}/native-bw150/v1/start?restart_count={restart}",
        headers={"Authorization": "Bearer "+token},
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as reply:
            data = json.load(reply)
    except urllib.error.HTTPError as exc:
        raise PermissionError from exc
    row = data["inputs"]
    binding = row["role_binding"]
    if (row["model_instance_id"], data["restart_count"], binding["role"]) != (
        instance, restart, {Role.SOURCE:"prefill",Role.SINK:"decode"}[role],
    ):
        raise PermissionError
    return Worker(
        role, str(binding["worker_id"]), str(instance), f"{binding['server_generation']}/{restart}",
        f"{row['model_id']}/{row['revision_id']}/{row['execution_id']}",
        canonical(binding["artifact"]),
    )

def exercise(server, instances, token, other_token):
    # Explicit fixture mode: no real model/gateway invocation, both roles on the one assigned Worker.
    assignments = {r:read_assignment(server,r,i,0,token) for r,i in zip(Role,instances)}
    source,sink = assignments.values()
    assert source.worker_id == sink.worker_id and source.assignment_id != sink.assignment_id
    assert source.deployment_id == sink.deployment_id and source.artifact_sha256 == sink.artifact_sha256
    ledger = TransportLedger()
    appointments = dict(zip(Role,instances))
    dispatch = {
        "connected": ledger.connected, "arm": ledger.arm_receive, "receipt": ledger.complete_side,
        "claim": ledger.claim_decode,
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/fixture/event":
                self.send_error(404)
                return
            try:
                n = int(self.headers.get("Content-Length","0"))
                if not 0 < n <= 4096:
                    raise ValueError
                event = json.loads(self.rfile.read(n))
                role = Role(event["role"])
                auth = self.headers.get("Authorization","")
                actor = read_assignment(
                    server,role,appointments[role],event["restart"],
                    auth.removeprefix("Bearer ") if auth.startswith("Bearer ") else None,
                )
                if actor != assignments[role]:
                    raise PermissionError
                action = event["action"]
                result = None
                if action == "prepare":
                    bound = ledger.prepared(event["attempt"],actor,event["desc"])
                    result = asdict(bound) if bound else None
                elif action == "reap":
                    ledger.reclaimed(event["attempt"],actor,Quiescence(event["proof"]))
                elif action == "finished":
                    result = ledger.decode_finished(actor,Bound(**event["bound"]),event["tokens"])
                else:
                    dispatch[action](actor,Bound(**event["bound"]))
                status,payload = 200,{"result":result}
            except PermissionError:
                status,payload = 403,{}
            except (TypeError,KeyError,ValueError):
                status,payload = 409,{}
            wire = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(wire)))
            self.end_headers()
            self.wfile.write(wire)

    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as control:
        runner = Thread(target=control.serve_forever,daemon=True)
        runner.start()
        def send(role, action, *, actor=token, restart=0, expect=200, **kwargs):
            auth = {"Authorization":"Bearer "+actor} if actor else {}
            data = {"role":role,"action":action,"restart":restart,**kwargs}
            request = urllib.request.Request(
                f"http://127.0.0.1:{control.server_port}/fixture/event",
                json.dumps(data).encode(), auth,
            )
            try:
                with urllib.request.urlopen(request,timeout=4) as response:
                    code,document = response.status,json.load(response)
            except urllib.error.HTTPError as exc:
                code,document = exc.code,{}
            assert code == expect,(role,action,code,expect)
            return document.get("result")

        def run(case):
            # Deterministic CPU token records, not tokenizer output or GPU KV.
            records = shake_256(b"native-bw150-fixture-cpu-token-records").digest(65536)
            token_width = 1024
            new_attempt = uuid4().hex
            offer = Offer(new_attempt,"fixture-request","fixture-only",source.deployment_id,
                source.artifact_sha256,canonical("cpu-records-v1"),canonical("synthetic-input"),
                sha256(records).hexdigest(),len(records),len(records)//token_width)
            ledger.open(offer,source,sink,20_000_000_000)
            send_fd, receive_fd = socket.socketpair()
            with send_fd, receive_fd:
                send_fd.settimeout(3)
                receive_fd.settimeout(3)
                send(Role.SOURCE,"prepare",actor=other_token,expect=403,attempt=new_attempt,desc=canonical("P"))
                send(Role.SINK,"prepare",actor=None,expect=403,attempt=new_attempt,desc=canonical("D"))
                send(Role.SINK,"prepare",restart=1,expect=403,attempt=new_attempt,desc=canonical("D"))
                send(Role.SOURCE,"prepare",attempt=new_attempt,desc=canonical("P"))
                bound = send(Role.SINK,"prepare",attempt=new_attempt,desc=canonical("D"))
                send(Role.SOURCE,"connected",bound=bound)
                send(Role.SINK,"arm",bound=bound,expect=409)
                send(Role.SINK,"connected",bound=bound)
                send(Role.SINK,"arm",bound=bound)
                wire = records if case == "positive" else records[:-1] + bytes((records[-1] ^ 1,))
                send_fd.sendall(wire)
                send_fd.shutdown(socket.SHUT_WR)
                pieces = []
                while block := receive_fd.recv(8192):
                    pieces.append(block)
                received = b"".join(pieces)
                if case == "positive":
                    assert received == records
                    send(Role.SOURCE,"receipt",bound=bound)
                    send(Role.SINK,"claim",bound=bound,expect=409)
                    send(Role.SINK,"receipt",bound={**bound,"nbytes":len(received)-1},expect=409)
                    send(Role.SINK,"receipt",bound={**bound,"payload_sha256":sha256(received).hexdigest()})
                    send(Role.SINK,"claim",bound=bound)
                    send(Role.SINK,"claim",bound=bound,expect=409)
                    count = sum(1 for i in range(0,len(received),token_width) if len(received[i:i+token_width]) == token_width)
                    assert send(Role.SINK,"finished",bound=bound,tokens=count) == Stop.COMPLETE
                    assert count == offer.tokens
                    print(f"NATIVE_ASSIGNMENT_CPU_ONLY verified_bytes={len(received)} synthetic_records={count} sha256={offer.payload_sha256}",flush=True)
                else:
                    assert sha256(received).hexdigest() != offer.payload_sha256
                    send(Role.SOURCE,"receipt",bound=bound)
                    send(Role.SINK,"receipt",bound={**bound,"payload_sha256":sha256(received).hexdigest()},expect=409)
                    send(Role.SINK,"claim",bound=bound,expect=409)
                    ledger.cancel(new_attempt)
            assert send_fd.fileno() == receive_fd.fileno() == -1
            expected = Stop.COMPLETE if case == "positive" else Stop.CANCELLED
            assert ledger.status(new_attempt) == (Phase.STOPPING,expected)
            send(Role.SOURCE,"reap",attempt=new_attempt,proof=Quiescence.NATIVE_DRAINED)
            assert ledger.status(new_attempt) == (Phase.STOPPING,expected)
            send(Role.SINK,"reap",attempt=new_attempt,proof=Quiescence.NATIVE_DRAINED)
            assert ledger.status(new_attempt) == (Phase.REAPED,expected)
            send(Role.SINK,"claim",bound=bound,expect=409)
        try:
            # Same logical request can retry after a corrupt attempt is fully reaped,
            # but its transport generation cannot be reused.
            run("corrupt")
            run("positive")
            print("NATIVE_ASSIGNMENT_DENY_UNASSIGNED_ANONYMOUS_STALE_CORRUPT_DUPLICATE_REAP_PASS",flush=True)
        finally:
            control.shutdown()
            runner.join(timeout=3)
            assert not runner.is_alive()
