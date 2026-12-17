#!/usr/bin/env python3
"""Read-only IPv6 route dump: report the wire shape behind UCX #12070."""

from dataclasses import asdict, dataclass
import json
import secrets
import socket
import struct
import time


_HEADER = struct.Struct("=IHHII")
_ROUTE = struct.Struct("=BBBBBBBBI")
_STATUS = struct.Struct("=i")

_RTM_NEWROUTE, _RTM_GETROUTE = 24, 26
_NLMSG_DONE = 3
_NLM_F_REQUEST, _NLM_F_DUMP, _NLM_F_DUMP_INTR = 1, 0x300, 0x10


@dataclass(frozen=True)
class Result:
    status: str
    reason: str


class RouteDump:
    """Classify datagram boundaries without retaining or exposing routes."""

    def __init__(self, seq: int):
        self._seq = seq
        self._saw_route = False

    def consume(self, data: bytes, *, truncated: bool = False) -> Result | None:
        if truncated or not data:
            return Result("unknown", "empty_or_truncated")
        offset = 0
        route_here = False
        done = False
        while offset < len(data):
            available = len(data) - offset
            if available < _HEADER.size:
                return Result("unknown", "invalid_header")
            size, kind, flags, seq, _ = _HEADER.unpack_from(data, offset)
            if not (_HEADER.size <= size <= available):
                return Result("unknown", "invalid_message_size")
            payload = data[offset + _HEADER.size : offset + size]
            offset += min((size + 3) & ~3, available)
            if seq != self._seq:
                continue
            if done or flags & _NLM_F_DUMP_INTR:
                return Result("unknown", "interrupted_or_duplicate_done")
            if kind == _RTM_NEWROUTE:
                if len(payload) < _ROUTE.size or payload[0] != socket.AF_INET6:
                    return Result("unknown", "invalid_ipv6_route")
                route_here = self._saw_route = True
            elif kind == _NLMSG_DONE:
                if len(payload) < _STATUS.size or _STATUS.unpack_from(payload)[0] != 0:
                    return Result("unknown", "unsuccessful_dump")
                done = True
            else:
                return Result("unknown", "unexpected_message")
        if not done:
            return None
        if route_here:
            return Result("coalesced", "ipv6_route_and_done_share_datagram")
        if not self._saw_route:
            return Result("unknown", "no_ipv6_route_sample")
        return Result("clean", "done_in_separate_datagram")


def probe() -> Result:
    """Make one local kernel request and enforce time, buffer and batch limits."""
    if not hasattr(socket, "AF_NETLINK"):
        return Result("unknown", "netlink_unavailable")
    seq = secrets.randbelow((1 << 32) - 1) + 1
    parser = RouteDump(seq)
    deadline = time.monotonic() + 2.0
    payload = _ROUTE.pack(socket.AF_INET6, 0, 0, 0, 0, 0, 0, 0, 0)
    try:
        with socket.socket(
            socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE
        ) as s:
            s.settimeout(2.0)
            s.bind((0, 0))
            header = _HEADER.pack(
                _HEADER.size + len(payload),
                _RTM_GETROUTE,
                _NLM_F_REQUEST | _NLM_F_DUMP,
                seq,
                s.getsockname()[0],
            )
            s.sendto(header + payload, (0, 0))
            for _ in range(128):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return Result("unknown", "timeout")
                s.settimeout(remaining)
                data, _, flags, sender = s.recvmsg(262144)
                if sender != (0, 0):
                    continue
                result = parser.consume(data, truncated=bool(flags & socket.MSG_TRUNC))
                if result is not None:
                    return result
    except TimeoutError:
        return Result("unknown", "timeout")
    except OSError:
        return Result("unknown", "netlink_io_unavailable")
    return Result("unknown", "datagram_limit")


if __name__ == "__main__":
    result = probe()
    print(json.dumps(asdict(result), sort_keys=True))
    raise SystemExit({"clean": 0, "coalesced": 1, "unknown": 2}[result.status])
