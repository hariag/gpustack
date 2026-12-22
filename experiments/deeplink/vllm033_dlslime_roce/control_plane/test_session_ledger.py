from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest import TestCase
from session_ledger import Bound, Offer, Phase, Quiescence, Role, Stop, TransportLedger, Worker

class LedgerTest(TestCase):
    def setUp(self):
        self.now = 1
        self.source=Worker(Role.SOURCE,"worker-s","instance-p","g1","deploy","a"*64)
        self.sink=Worker(Role.SINK,"worker-d","instance-d","g2","deploy","b"*64)
        self.offer=Offer("a"*32,"req","tenant","deploy","c"*64,"d"*64,"e"*64,"f"*64,5505024,48)
        self.ledger=TransportLedger(lambda:self.now,max_live=2,max_history=4)
        self.ledger.open(self.offer,self.source,self.sink,100)

    def pair(self,offer=None):
        o=offer or self.offer
        self.assertIsNone(self.ledger.prepared(o.attempt,self.source,"8"*64))
        return self.ledger.prepared(o.attempt,self.sink,"9"*64)

    def stage(self):
        b=self.pair()
        self.ledger.connected(self.source,b)
        self.ledger.connected(self.sink,b)
        self.ledger.arm_receive(self.sink,b)
        self.ledger.complete_side(self.source,b)
        self.ledger.complete_side(self.sink,b)
        return b

    def test_complete_and_both_reap(self):
        b=self.stage()
        self.ledger.claim_decode(self.sink,b)
        self.assertIs(self.ledger.decode_finished(self.sink,b,48),Stop.COMPLETE)
        self.ledger.reclaimed(b.attempt,self.source,Quiescence.NATIVE_DRAINED)
        self.assertEqual(self.ledger.status(b.attempt),(Phase.STOPPING,Stop.COMPLETE))
        self.ledger.reclaimed(b.attempt,self.sink,Quiescence.PROCESS_REAPED)
        self.assertEqual(self.ledger.status(b.attempt),(Phase.REAPED,Stop.COMPLETE))
        with self.assertRaisesRegex(ValueError,"reused"):
            self.ledger.open(self.offer,self.source,self.sink,100)

    def test_wait_for_both_connected_and_sink_arm(self):
        b=self.pair()
        self.ledger.connected(self.source,b)
        with self.assertRaises(ValueError):
            self.ledger.arm_receive(self.sink,b)
        self.ledger.connected(self.sink,b)
        with self.assertRaises(ValueError):
            self.ledger.arm_receive(self.source,b)
        with self.assertRaises(ValueError):
            self.ledger.complete_side(self.source,b)
        self.ledger.arm_receive(self.sink,b)
        self.ledger.complete_side(self.sink,b)
        with self.assertRaises(ValueError):
            self.ledger.claim_decode(self.sink,b)

    def test_wrong_receipt_and_worker_generation(self):
        b=self.pair()
        for forged in (replace(self.source,generation="old"),replace(self.source,worker_id="evil"),
                       replace(self.source,assignment_id="old"),replace(self.source,artifact_sha256="0"*64)):
            with self.subTest(forged=forged), self.assertRaisesRegex(ValueError,"unauthorized"):
                self.ledger.connected(forged,b)
        for worker in (self.source,self.sink):
            self.ledger.connected(worker,b)
        self.ledger.arm_receive(self.sink,b)
        for bad in (replace(b,nbytes=b.nbytes-1),replace(b,payload_sha256="0"*64),replace(b,pair_sha256="0"*64)):
            with self.assertRaises(ValueError):
                self.ledger.complete_side(self.source,bad)
        self.assertEqual(self.ledger.status(b.attempt),(Phase.ARMED,None))

    def test_old_pair_does_not_cross_attempt_even_same_descriptors(self):
        old=self.pair()
        self.ledger.cancel(old.attempt)
        for worker in (self.source,self.sink):
            self.ledger.reclaimed(old.attempt,worker,Quiescence.PROCESS_REAPED)
        nxt=replace(self.offer,attempt="b"*32)
        self.ledger.open(nxt,self.source,self.sink,100)
        new=self.pair(nxt)
        self.assertNotEqual(old.pair_sha256,new.pair_sha256)
        with self.assertRaises(ValueError):
            self.ledger.connected(self.source,replace(old,attempt=new.attempt))

    def test_deadline_does_not_forge_reap(self):
        b=self.pair()
        self.now=101
        with self.assertRaises(ValueError):
            self.ledger.connected(self.source,b)
        self.assertEqual(self.ledger.status(b.attempt),(Phase.STOPPING,Stop.EXPIRED))
        with self.assertRaises(ValueError):
            self.ledger.reclaimed(b.attempt,self.sink,Quiescence.NEVER_STARTED)
        self.ledger.reclaimed(b.attempt,self.sink,Quiescence.PROCESS_REAPED)
        self.assertEqual(self.ledger.status(b.attempt),(Phase.STOPPING,Stop.EXPIRED))

    def test_preflight_fail_both_never_started(self):
        self.ledger.worker_failed(self.offer.attempt,self.source)
        for worker in (self.source,self.sink):
            self.ledger.reclaimed(self.offer.attempt,worker,Quiescence.NEVER_STARTED)
        self.assertEqual(self.ledger.status(self.offer.attempt),(Phase.REAPED,Stop.WORKER_FAILED))

    def test_decode_must_consume_actual_expected_external_tokens(self):
        b=self.stage(); self.ledger.claim_decode(self.sink,b)
        self.assertIs(self.ledger.decode_finished(self.sink,b,0),Stop.DECODE_FAILED)

    def test_single_decode_claim_under_concurrency(self):
        b=self.stage()
        def claim(_):
            try:
                self.ledger.claim_decode(self.sink,b)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(8) as t:
            self.assertEqual(sum(t.map(claim,range(32))),1)

    def test_bounds_and_unique_active_logical_request(self):
        for offer in (replace(self.offer,attempt="b"*32),
                      replace(self.offer,attempt="c"*32,nbytes=1<<29),
                      replace(self.offer,attempt="d"*32,tokens=True)):
            with self.assertRaises(ValueError):
                self.ledger.open(offer,self.source,self.sink,100)
        other=replace(self.offer,attempt="e"*32,request_id="other")
        self.ledger.open(other,self.source,self.sink,100)
        with self.assertRaises(ValueError):
            self.ledger.open(replace(other,attempt="f"*32,request_id="third"),self.source,self.sink,100)
