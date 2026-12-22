from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest import TestCase
from kv_lease import LeaseBook
from kv_wire import Offer, checksum

class TestLease(TestCase):
    def setUp(self):
        self.now = 0
        self.data = b"1234"
        self.offer = Offer(1, "attempt", "A", "g1", "1" * 64, "2" * 64,
                           16, len(self.data), checksum(self.data), 10)
        self.book = LeaseBook(lambda: self.now, 4)

    def test_only_one_claim(self):
        self.book.publish(self.offer, self.data, 10)
        def claim_or_none():
            try:
                return self.book.claim(self.offer)
            except ValueError:
                return None
        with ThreadPoolExecutor(8) as pool:
            claims = [x for x in pool.map(lambda _: claim_or_none(), range(32)) if x]
        self.assertEqual(len(claims), 1)
        tag, value = claims[0]
        self.assertEqual(value, self.data)
        self.assertTrue(self.book.finish_transport("attempt", tag))
        self.assertEqual(self.book.sweep(), 0)

    def test_replay_refused_after_success(self):
        self.book.publish(self.offer, self.data, 10)
        tag, _ = self.book.claim(self.offer)
        self.assertTrue(self.book.finish_transport("attempt", tag))
        with self.assertRaises(ValueError):
            self.book.publish(self.offer, self.data, 10)
        with self.assertRaises(ValueError):
            self.book.claim(self.offer)

    def test_cancel_keeps_bytes_until_completion(self):
        self.book.publish(self.offer, self.data, 10)
        tag, _ = self.book.claim(self.offer)
        self.assertTrue(self.book.cancel("attempt"))
        self.assertEqual(self.book.sweep(), 4)
        with self.assertRaises(ValueError):
            self.book.finish_transport("attempt", "wrong-owner")
        self.assertFalse(self.book.finish_transport("attempt", tag))
        self.assertEqual(self.book.sweep(), 0)

    def test_expiry_and_no_overcommit(self):
        self.book.publish(self.offer, self.data, 10)
        with self.assertRaises(ValueError):
            self.book.publish(replace(self.offer, attempt="other"), self.data, 10)
        with self.assertRaises(ValueError):
            self.book.claim(replace(self.offer, tenant="B"))
        self.now = 10
        self.assertEqual(self.book.sweep(), 0)
        with self.assertRaises(ValueError):
            self.book.claim(self.offer)

    def test_bytes_held_after_lease_expiry_if_claimed(self):
        self.book.publish(self.offer, self.data, 10)
        tag, _ = self.book.claim(self.offer)
        self.now = 10
        self.assertEqual(self.book.sweep(), 4)
        self.assertFalse(self.book.finish_transport("attempt", tag))
        self.assertEqual(self.book.sweep(), 0)
