import hashlib
import unittest
from dataclasses import replace
from kv_wire import Layout, Offer, checksum, digest, full_prefix, pack_blocks

class TestWire(unittest.TestCase):
    def setUp(self):
        self.l = Layout("a" * 64, 16, 2, 4, "float16", ("layers.0", "layers.1"))
        self.c = [bytes([i]) * self.l.block_bytes for i in range(4)]
        self.p = pack_blocks(self.l, 2, self.c)
        self.ctx = dict(attempt="req-1", tenant="tenant-1", generation="worker-2",
                        prompt_fingerprint=digest([3] * 33), prompt_tokens=33, now_ns=1)
        self.o = Offer(1, self.ctx["attempt"], self.ctx["tenant"], self.ctx["generation"],
                       self.ctx["prompt_fingerprint"], self.l.fingerprint, 32,
                       len(self.p), checksum(self.p), 20_000_000_000)

    def test_good(self):
        self.assertEqual(self.o.validate(self.l, **self.ctx), 2)
        self.o.verify_payload(self.p)
        self.assertEqual(self.p, bytearray(b"".join(self.c)))
        self.assertEqual(checksum(self.p), hashlib.sha256(b"".join(self.c)).hexdigest())

    def test_identity_and_layout(self):
        for field, value in [("tenant", "other"), ("generation", "other"), ("attempt", "other"),
                             ("prompt_fingerprint", "b"*64), ("layout_fingerprint", "b"*64)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                replace(self.o, **{field:value}).validate(self.l, **self.ctx)
        for l in [replace(self.l, dtype="bfloat16"), replace(self.l, head_size=5),
                  replace(self.l, layer_names=("layers.1", "layers.0"))]:
            with self.subTest(l=l), self.assertRaises(ValueError):
                self.o.validate(l, **self.ctx)

    def test_bounds(self):
        for field, value in [("expires_ns", 1), ("expires_ns", 60_000_000_000), ("tokens", 33),
                             ("tokens", 48), ("nbytes", len(self.p)-1), ("nbytes", True),
                             ("payload_sha256", "anything"), ("version", True)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                replace(self.o, **{field:value}).validate(self.l, **self.ctx)
        for n, want in [(1,0),(16,0),(17,16),(32,16),(33,32)]:
            self.assertEqual(full_prefix(n, 16), want)

    def test_truncated_oversized_invalid_or_corrupted(self):
        for chunks in [self.c[:-1], self.c+[self.c[0]], [b""]+self.c[1:]]:
            with self.assertRaises(ValueError):
                pack_blocks(self.l, 2, chunks)
        for packet in [self.p[:-1], self.p + b"z", b"x" + self.p[1:]]:
            with self.assertRaises(ValueError):
                self.o.verify_payload(packet)
