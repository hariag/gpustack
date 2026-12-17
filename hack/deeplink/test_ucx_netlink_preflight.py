import socket
import struct
import unittest
from unittest.mock import patch

from hack.deeplink import ucx_netlink_preflight as preflight


def message(kind, body, *, seq=12, flags=0):
    return struct.pack("=IHHII", 16 + len(body), kind, flags, seq, 0) + body


def route(**kwargs):
    return message(24, bytes([socket.AF_INET6]) + bytes(11), **kwargs)


def done(status=0, **kwargs):
    return message(3, struct.pack("=i", status), **kwargs)


class RouteDumpTest(unittest.TestCase):
    def test_combined(self):
        result = preflight.RouteDump(12).consume(route() + done())
        self.assertEqual(result.status, "coalesced")

    def test_clean(self):
        parser = preflight.RouteDump(12)
        self.assertIsNone(parser.consume(route() + route()))
        self.assertEqual(parser.consume(done()).status, "clean")

    def test_no_route_not_clean(self):
        self.assertEqual(preflight.RouteDump(12).consume(done()).status, "unknown")

    def test_wrong_sequence_is_not_a_sample(self):
        parser = preflight.RouteDump(12)
        self.assertIsNone(parser.consume(route(seq=11) + done(seq=11)))
        self.assertEqual(parser.consume(done()).status, "unknown")

    def test_interrupted_negative_or_malformed_not_clean(self):
        specimens = [
            route() + done(flags=0x10),
            route() + done(-4),
            route() + done() + b"partial",
            route() + done() + done(),
            message(24, b""),
            message(2, bytes(4)),
        ]
        for data in specimens:
            with self.subTest(data=data):
                self.assertEqual(
                    preflight.RouteDump(12).consume(data).status, "unknown"
                )

    def test_truncated_not_clean(self):
        result = preflight.RouteDump(12).consume(route() + done(), truncated=True)
        self.assertEqual(result.status, "unknown")

    def test_timeout_is_unknown(self):
        with patch.object(preflight.socket, "socket", side_effect=TimeoutError):
            self.assertEqual(preflight.probe(), preflight.Result("unknown", "timeout"))


if __name__ == "__main__":
    unittest.main()
