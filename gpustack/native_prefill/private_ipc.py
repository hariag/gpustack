"""Private deployment IPC. Roles are inherited endpoints, never wire fields."""

import asyncio
from base64 import b64decode, b64encode
from dataclasses import asdict
import json
import socket
import struct
from threading import Event, Lock, Thread
from types import SimpleNamespace

from gpustack.native_prefill.local_control import LocalEngineControl
from gpustack.prefill_owner_runtime import NativePin, NativeReadback, OwnerRuntimeError


_MAX_FRAME = 2 * 1024 * 1024
_FRONTEND = {
    "enroll",
    "await_pin",
    "claim",
    "readbacks",
    "fence",
    "released",
}
_SCHEDULER = {
    "for_native",
    "bind_native",
    "tracker_metadata",
    "submitted",
    "pinned",
    "claimed",
    "release_plan",
    "release_done",
    "finished",
}
_RANK = {"authorized_retrieve", "record_readback"}


class PrivateIPCError(OwnerRuntimeError):
    pass


def _pack(data):
    if isinstance(data, bytes):
        return {"$worker_bytes": b64encode(data).decode("ascii")}
    raise TypeError("unsupported native IPC fields")


def _unpack(obj):
    if set(obj) == {"$worker_bytes"}:
        return b64decode(obj["$worker_bytes"], validate=True)
    return obj


def _exact(sock, n):
    chunks = bytearray()
    while len(chunks) < n:
        chunk = sock.recv(n - len(chunks))
        if not chunk:
            raise EOFError("native IPC peer closed")
        chunks.extend(chunk)
    return chunks


def _read(sock, *, idle=False, timeout):
    if idle:
        sock.settimeout(None)
    prefix = _exact(sock, 1)
    sock.settimeout(timeout)
    length = struct.unpack("!I", prefix + _exact(sock, 3))[0]
    if not 0 < length <= _MAX_FRAME:
        raise PrivateIPCError("native IPC frame limit")
    return json.loads(_exact(sock, length), object_hook=_unpack)


def _write(sock, data):
    encoded = json.dumps(data, default=_pack, allow_nan=False).encode()
    if not 0 < len(encoded) <= _MAX_FRAME:
        raise PrivateIPCError("native IPC frame limit")
    sock.sendall(struct.pack("!I", len(encoded)) + encoded)


class PrivateBroker:
    """Parent keeps broker endpoints; give corresponding peers to trusted children.

    Use explicit spawn-capability passing. Do not fork with all endpoints
    open, copy descriptors into model public APIs, or publish any listener.
    """

    def __init__(self, binding, *, deadline=5.0):
        self.binding = binding
        self.control = LocalEngineControl(binding, deadline=deadline)
        self.deadline = deadline
        self._roles = {}
        self._threads = []
        self._broken = Event()
        self._closing = Event()
        self._ready = Event()
        self._bound = set()
        self._bind_lock = Lock()

    def role_peer(self, role, rank=None):
        """Called by the deployment launcher before starting child roles."""
        if role not in ("frontend", "scheduler", "rank"):
            raise ValueError("invalid native role")
        if role == "rank":
            if type(rank) is not int or not 0 <= rank < self.binding.ranks:
                raise ValueError("unexpected native rank")
        elif rank is not None:
            raise ValueError("rank is valid only for native device role")
        key = role, rank
        if key in self._roles or self._threads or self._closing.is_set():
            raise ValueError("native role cannot be changed")
        parent, child = socket.socketpair(socket.AF_UNIX)
        self._roles[key] = parent
        return child

    def start(self):
        expected = {("frontend", None), ("scheduler", None)} | {
            ("rank", rank) for rank in range(self.binding.ranks)
        }
        if set(self._roles) != expected or self._threads or self._closing.is_set():
            raise ValueError("native cohort is incomplete or already started")
        for (role, rank), parent in self._roles.items():
            thread = Thread(target=self._serve, args=(role, rank, parent), daemon=True)
            self._threads.append(thread)
            thread.start()

    def wait_ready(self, timeout):
        if (
            not self._ready.wait(timeout)
            or self._broken.is_set()
            or self._closing.is_set()
        ):
            raise PrivateIPCError("native launch cohort did not attach")
        with self._bind_lock:
            if self._bound != set(self._roles):
                raise PrivateIPCError("native launch cohort is incomplete")

    def _serve(self, role, rank, sock):
        try:
            # An explicit hello lets each child confirm the launcher assigned
            # the intended endpoint. It never gives a child a new role.
            _write(sock, {"role": role, "rank": rank, "epoch": self.binding.epoch})
            # Ack goes on the role's inherited descriptor, not through a
            # request or any verifier-supplied identity. No operations before ack.
            hello = _read(sock, idle=True, timeout=self.deadline)
            if hello != {"op": "attach", "args": []}:
                raise PrivateIPCError("native role did not attach")
            _write(sock, {"ok": True, "result": None})
            with self._bind_lock:
                self._bound.add((role, rank))
                if self._bound == set(self._roles):
                    self._ready.set()
            while not self._closing.is_set():
                msg = _read(sock, idle=True, timeout=self.deadline)
                if (
                    not isinstance(msg, dict)
                    or set(msg) != {"op", "args"}
                    or not isinstance(msg["args"], list)
                ):
                    raise PrivateIPCError("invalid native IPC envelope")
                try:
                    result = self._dispatch(role, rank, msg["op"], msg["args"])
                    _write(sock, {"ok": True, "result": result})
                except (
                    PrivateIPCError,
                    OwnerRuntimeError,
                    TypeError,
                    ValueError,
                    TimeoutError,
                    IndexError,
                    KeyError,
                ):
                    # Do not return phase fields or operation details to another role.
                    _write(sock, {"ok": False})
        except (EOFError, OSError, ValueError, PrivateIPCError):
            if not self._closing.is_set():
                self._broken.set()
                self._ready.set()
                self.control.invalidate()
        finally:
            sock.close()

    def _dispatch(self, role, rank, op, args):
        if self._broken.is_set() or self._closing.is_set():
            raise PrivateIPCError("native process cohort is unavailable")
        allowed = {"frontend": _FRONTEND, "scheduler": _SCHEDULER, "rank": _RANK}[role]
        if not isinstance(op, str) or op not in allowed:
            raise PrivateIPCError("native IPC operation is not allowed for role")
        if op == "record_readback":
            shard = NativeReadback(**args[0])
            if type(shard.rank) is not int or shard.rank != rank:
                raise PrivateIPCError("native device report came from wrong rank")
            return self.control.record_readback(shard)
        if op == "release_plan":
            return self.control.unclaimed_release_plan(*args)
        if op == "release_done":
            return self.control.unclaimed_release_done(*args)
        if op == "enroll":
            args[2] = tuple(args[2])
        if op == "bind_native":
            args[2] = tuple(args[2])
        result = getattr(self.control, op)(*args)
        if asyncio.iscoroutine(result):
            result = asyncio.run(result)
        if self._broken.is_set() or self._closing.is_set():
            raise PrivateIPCError("native cohort disconnected during work")
        if result is None:
            return None
        if op == "for_native":
            return {"submitted": result.submitted}
        if op == "authorized_retrieve":
            return {"attempt": result.attempt, "tokens": result.tokens}
        if op == "await_pin":
            return asdict(result)
        if op == "readbacks":
            return [asdict(shard) for shard in result]
        return result

    def close(self):
        self._closing.set()
        self._ready.set()
        self.control.invalidate()
        for sock in self._roles.values():
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
        for thread in self._threads:
            thread.join(timeout=self.deadline + 1)


class PrivateRole:
    def __init__(self, sock, binding, *, role, rank=None, deadline=8.0):
        self.sock = sock
        self.binding = binding
        self.deadline = deadline
        self._lock = Lock()
        sock.settimeout(deadline)
        announcement = _read(sock, timeout=deadline)
        if announcement != {"role": role, "rank": rank, "epoch": binding.epoch}:
            sock.close()
            raise PrivateIPCError("native launch role binding failed")
        self.call("attach")
        self.role, self.rank = role, rank
        self.allowed = {"frontend": _FRONTEND, "scheduler": _SCHEDULER, "rank": _RANK}[
            role
        ]

    def close(self):
        self.sock.close()

    def call(self, op, *args):
        with self._lock:
            try:
                _write(self.sock, {"op": op, "args": args})
                reply = _read(self.sock, timeout=self.deadline)
            except (EOFError, OSError, ValueError) as exc:
                self.sock.close()
                raise PrivateIPCError("native IPC closed without confirmation") from exc
            if (
                not isinstance(reply, dict)
                or reply.get("ok") is not True
                or "result" not in reply
            ):
                raise PrivateIPCError("native IPC operation was not confirmed")
            return reply["result"]

    def __getattr__(self, name):
        if name in _FRONTEND and name in self.allowed:

            async def frontend(*args):
                result = await asyncio.to_thread(self.call, name, *args)
                if name == "await_pin" and result is not None:
                    return NativePin(**result)
                if name == "readbacks":
                    return tuple(NativeReadback(**shard) for shard in result)
                return result

            return frontend
        if name in self.allowed:

            def native(*args):
                if name == "record_readback":
                    args = (asdict(args[0]),)
                result = self.call(name, *args)
                if name in ("for_native", "authorized_retrieve") and result is not None:
                    return SimpleNamespace(**result)
                return result

            return native
        raise AttributeError(name)

    def release_unclaimed(self, native, adapter):
        # Actual native releases are performed in the scheduler process.
        # Broker must receive positive confirmation before terminal receipt.
        args = self.call("release_plan", native)
        if args is not None:
            adapter.free_lookup_locks(**args)
            self.call("release_done", native)
