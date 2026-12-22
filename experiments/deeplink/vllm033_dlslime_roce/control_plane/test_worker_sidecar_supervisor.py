"""Exercise exact native sidecar CLI with a CPU-only test transport implementation."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
from time import monotonic,sleep
import unittest

from session_ledger import Bound,Role,Worker
from worker_sidecar_supervisor import ReviewedProgram,RoleRuntime,RoleSupervisor

CPU_TEST_DLSLIME = """
from pathlib import Path
import ctypes
import socket

class Completion:
    def __init__(self, op):
        self.op=op
    def wait(self):
        self.op()
        return 0

class RDMAEndpoint:
    def __init__(self, **unused):
        self.path=str(Path.cwd()/'wire.sock')
        self.s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.s.settimeout(3)
        self.s.bind(self.path)
        self.s.listen(1)
    def endpoint_info(self):
        return {'cpu_test_only_socket':self.path}
    def connect(self, peer):
        self.peer=peer['cpu_test_only_socket']
    def send(self, memory):
        addr,_,count=memory
        def copy():
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
                s.settimeout(3); s.connect(self.peer)
                s.sendall(ctypes.string_at(addr,count))
        return Completion(copy)
    def recv(self, memory):
        addr,_,count=memory
        def copy():
            accepted,_=self.s.accept()
            with accepted:
                pending=count
                while pending:
                    part=accepted.recv(pending)
                    if not part: raise IOError("incomplete CPU packet")
                    ctypes.memmove(addr+count-pending,part,len(part))
                    pending-=len(part)
        return Completion(copy)
"""


class WorkerLifecycle(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="dlw-")
        self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name).resolve()
        self.script=Path(__file__).resolve().with_name("worker_dlslime_sidecar.py")
        (root/"dlslime.py").write_text(CPU_TEST_DLSLIME)
        self.pin=sha256(self.script.read_bytes()).hexdigest()
        self.program=ReviewedProgram(Path(sys.executable),self.script,self.pin,"fixture",(("PYTHONPATH",str(root)),))
        self.current={}
        self.drain={}
        self.stages={}
        self.roots={}
        self.supervisors={}
        self.now=10
        for role in Role:
            stamp=RoleRuntime(Worker(role,"worker",role.value,"1","deployment","a"*64),
                              "workload-"+role.value,"b"*64,"fixture-accelerator-"+role.value)
            self.current[role]=stamp
            self.drain[role]=True
            work=root/(role.value+"-control")
            stage=root/(role.value+"-stage")
            work.mkdir(mode=0o700);stage.mkdir(mode=0o700)
            self.roots[role]=work
            self.stages[role]=stage
            m=RoleSupervisor(work,stage,stamp,self.program,lambda r=role:self.current[r],
                             lambda _a,r=role:self.drain[r],clock=lambda:self.now)
            self.supervisors[role]=m
            self.addCleanup(m.close)
        self.source,self.sink=self.supervisors.values()
        self.attempt="3"*32
        self.payload=(b"actual CPU transport test only"*210000)[:5_505_024]
        self.assertEqual(len(self.payload),5_505_024)

    def eventually(self, callback):
        until=monotonic()+5
        while monotonic()<until:
            val=callback()
            if val is not None:return val
            sleep(.01)
        self.fail("timed out waiting for actual sidecar output")

    def pair(self, attempt=None, source_packet=None):
        attempt=attempt or self.attempt
        self.source.open(attempt,source_packet=source_packet);self.sink.open(attempt)
        p=self.eventually(lambda:self.source.descriptor(attempt))
        d=self.eventually(lambda:self.sink.descriptor(attempt))
        self.source.connect(attempt,d);self.sink.connect(attempt,p)
        pair=self.eventually(lambda:self.source.ready(attempt))
        self.assertEqual(self.eventually(lambda:self.sink.ready(attempt)),pair)
        return Bound(attempt,pair,sha256(self.payload).hexdigest(),len(self.payload))

    def emit(self,bound,example=None):
        packet=self.stages[Role.SOURCE]/(bound.attempt+".kv")
        if not packet.exists(): packet.write_bytes(self.payload if example is None else example)
        self.source.submit(bound);self.sink.submit(bound)
        self.sink.allow_receive(bound)
        self.source.allow_send(self.eventually(lambda:self.sink.sink_arm(bound)))

    def test_actual_cpu_bytes_dual_receipt_and_engine_drained_cleanup(self):
        bound=self.pair()
        bad=replace(bound,pair_sha256="b"*64)
        with self.assertRaises(ValueError): self.source.submit(bad)
        self.emit(bound)
        self.assertEqual(self.eventually(lambda:self.source.receipt(bound)),bound)
        self.assertEqual(self.eventually(lambda:self.sink.receipt(bound)),bound)
        self.assertEqual((self.stages[Role.SINK]/(bound.attempt+".kv")).read_bytes(),self.payload)
        with self.assertRaises(ValueError): self.sink.receipt(bound)
        self.drain[Role.SINK]=False
        self.assertFalse(self.sink.finish(bound.attempt))
        self.assertTrue((self.stages[Role.SINK]/(bound.attempt+".kv")).is_file())
        self.assertTrue(self.source.finish(bound.attempt))
        self.drain[Role.SINK]=True
        self.assertTrue(self.sink.finish(bound.attempt))
        for role in Role:self.assertEqual(list(self.stages[role].iterdir()),[])
        with self.assertRaises(ValueError): self.sink.open(bound.attempt)

    def test_wrong_packet_fails_and_does_not_release_sink_for_decode(self):
        bound=self.pair()
        (self.stages[Role.SOURCE]/(bound.attempt+".kv")).write_bytes(self.payload[:-1]+bytes((self.payload[-1]^1,)))
        self.source.submit(bound);self.sink.submit(bound)
        self.sink.allow_receive(bound)
        arm=self.eventually(lambda:self.sink.sink_arm(bound))
        try: self.source.allow_send(arm)
        except ValueError as e: self.assertIn("sidecar failed",str(e))
        until=monotonic()+5
        while monotonic()<until:
            try: self.source.receipt(bound)
            except ValueError as e:
                self.assertIn("sidecar failed",str(e))
                break
            sleep(.01)
        else:self.fail("incorrect source packet was not refused")
        self.assertIsNone(self.sink.receipt(bound))
        self.assertTrue(self.sink.finish(bound.attempt))
        self.assertTrue(self.source.finish(bound.attempt))
        self.assertEqual(list(self.stages[Role.SINK].iterdir()),[])

    def test_cancel_stale_assignment_reaps_waiting_child_without_giving_receipt(self):
        bound=self.pair()
        self.current[Role.SOURCE]=replace(self.current[Role.SOURCE],workload_id="replacement")
        with self.assertRaises(ValueError): self.source.submit(bound)
        self.assertEqual(self.source.sweep(),[])
        self.assertFalse((self.roots[Role.SOURCE]/bound.attempt).exists())
        self.now+=31
        self.assertEqual(self.sink.sweep(),[])
        self.assertFalse((self.roots[Role.SINK]/bound.attempt).exists())

    def test_adopt_only_current_verified_prefill_packet(self):
        packet=self.stages[Role.SOURCE]/(self.attempt+".kv")
        packet.write_bytes(self.payload)
        with self.assertRaisesRegex(ValueError,"staged digest"):
            self.source.open(self.attempt,source_packet=(len(self.payload),"a"*64))
        with self.assertRaisesRegex(ValueError,"invalid source packet"):
            self.sink.open(self.attempt,source_packet=(len(self.payload),sha256(self.payload).hexdigest()))
        bound=self.pair(source_packet=(len(self.payload),sha256(self.payload).hexdigest()))
        self.emit(bound)
        self.assertEqual(self.eventually(lambda:self.source.receipt(bound)),bound)
        self.assertEqual(self.eventually(lambda:self.sink.receipt(bound)),bound)

    def test_wrong_binary_pin_never_starts(self):
        bad=RoleSupervisor(self.roots[Role.SOURCE],self.stages[Role.SOURCE],
                           self.current[Role.SOURCE],replace(self.program,script_sha256="c"*64),
                           lambda:self.current[Role.SOURCE],lambda _attempt:True)
        self.addCleanup(bad.close)
        with self.assertRaisesRegex(ValueError,"pin mismatch"):bad.open(self.attempt)
        self.assertEqual(list(self.roots[Role.SOURCE].iterdir()),[])

if __name__ == "__main__":
    unittest.main()
