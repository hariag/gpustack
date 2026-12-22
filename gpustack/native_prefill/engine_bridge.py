"""Explicit Worker-to-engine management bridge over a private Unix socket."""

from __future__ import annotations

import asyncio

from gpustack.native_prefill.active_authority import require_live_pd_role
from contextlib import asynccontextmanager
from dataclasses import asdict
import json
import os
from pathlib import Path
import re
import socket
import stat
import struct
from types import SimpleNamespace

from gpustack.prefill_owner_runtime import (
    Binding,
    NativePin,
    NativePrefill,
    NativeReadback,
    OwnerRuntimeError,
    WorkerOwnedPrefillRuntime,
)


_MAX_FRAME = 2 * 1024 * 1024


def _private_path(path, uid):
    p = Path(path)
    if (
        uid <= 0
        or os.geteuid() != uid
        or not p.is_absolute()
        or p.parent.resolve(strict=True) != p.parent
    ):
        raise OwnerRuntimeError("invalid private management volume")
    parent = p.parent.stat()
    if (
        parent.st_uid != uid
        or parent.st_mode & 0o077
        or not stat.S_ISDIR(parent.st_mode)
    ):
        raise OwnerRuntimeError("management directory is not deployment-private")
    return p


def _peer(writer, uid):
    sock = writer.get_extra_info("socket")
    if sock is None or sock.family != socket.AF_UNIX:
        raise OwnerRuntimeError("native management transport is not local")
    _, actual_uid, _ = struct.unpack(
        "3i",
        sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")),
    )
    if actual_uid != uid:
        raise OwnerRuntimeError("native management peer is not the launched owner")


async def _read(reader):
    n = struct.unpack("!I", await reader.readexactly(4))[0]
    if not 0 < n <= _MAX_FRAME:
        raise OwnerRuntimeError("bad native management frame")
    return json.loads(await reader.readexactly(n))


async def _write(writer, payload):
    encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
    if not 0 < len(encoded) <= _MAX_FRAME:
        raise OwnerRuntimeError("bad native management frame")
    writer.write(struct.pack("!I", len(encoded)) + encoded)
    await writer.drain()


class _Capture:
    def __init__(self, engine):
        self.engine = engine
        self.results = {}

    async def hold(self, attempt, token_ids, max_tokens):
        return await self.engine.hold(attempt, token_ids, max_tokens)

    async def resume(self, attempt, native):
        stage = await self.engine.resume(attempt, native)
        self.results[attempt] = stage
        return stage

    async def abort(self, attempt):
        try:
            await self.engine.abort(attempt)
        finally:
            self.results.pop(attempt, None)


class EngineManagementServer:
    def __init__(self, binding: Binding, engine, path, launch_uid, *, timeout=4):
        self.path = _private_path(path, launch_uid)
        self.uid = launch_uid
        self.binding = binding
        self.timeout = timeout
        self.engine = _Capture(engine)
        self.runtime = WorkerOwnedPrefillRuntime()
        self.server = None
        self.connections = set()
        self._inode = None

    async def start(self):
        if self.server is not None or os.path.lexists(self.path):
            raise OwnerRuntimeError("native management socket already exists")
        await self.runtime.register(self.binding, self.engine)
        try:
            self.server = await asyncio.start_unix_server(
                self._serve, path=self.path, start_serving=False
            )
            st = self.path.lstat()
            self._inode = (st.st_dev, st.st_ino)
            os.chmod(self.path, 0o600)
            await self.server.start_serving()
        except BaseException:
            await self.close()
            raise

    def _command(self, msg):
        if (
            type(msg) is not dict
            or msg.get("binding") != asdict(self.binding)
            or not isinstance(msg.get("attempt"), str)
            or not re.fullmatch("[0-9a-f]{32}", msg["attempt"])
        ):
            raise OwnerRuntimeError("native launch binding did not match")
        allowed = {"op", "binding", "attempt"}
        op = msg["op"]
        token_ids, limit, lease = None, None, None
        if op == "hold":
            allowed |= {"token_ids", "max_tokens"}
            token_ids, limit = msg.get("token_ids"), msg.get("max_tokens")
            if (
                type(token_ids) is not list
                or not 0 < len(token_ids) <= 65536
                or any(type(t) is not int or not 0 <= t < 2**31 for t in token_ids)
                or type(limit) is not int
                or not 0 < limit <= 65536
            ):
                raise OwnerRuntimeError("invalid native model inputs")
        elif op in ("resume", "abort"):
            allowed |= {"lease"}
            lease = msg.get("lease")
            if (lease is None and op == "resume") or (
                lease is not None
                and (type(lease) is not str or not re.fullmatch("[0-9a-f]{32}", lease))
            ):
                raise OwnerRuntimeError("invalid native reservation selector")
        elif op != "probe":
            raise OwnerRuntimeError("unsupported native management action")
        if set(msg) - allowed:
            raise OwnerRuntimeError("unexpected native management field")
        return op, SimpleNamespace(
            **asdict(self.binding),
            attempt=msg["attempt"],
            token_ids=token_ids,
            max_tokens=limit,
            lease=lease,
        )

    async def _operation(self, message):
        op, command = self._command(message)
        instance = self.binding.instance_id
        if op == "probe":
            return {
                "attached": True,
                "epoch": self.binding.epoch,
                "ranks": self.binding.ranks,
            }
        if op == "hold":
            return await self.runtime.reserve(instance, command)
        if op == "abort":
            return await self.runtime.release(instance, command)
        # Return the original device readbacks, not synthesized per-rank copies.
        checked = await self.runtime.resume(instance, command)
        captured = self.engine.results.get(command.attempt)
        if captured is None:
            raise OwnerRuntimeError("native device result was not retained")
        return {
            "checked": checked,
            "readbacks": [asdict(shard) for shard in captured.readbacks],
        }

    async def _serve(self, reader, writer):
        if len(self.connections) >= 64:
            writer.close()
            return
        this = asyncio.current_task()
        self.connections.add(this)
        try:
            _peer(writer, self.uid)
            async with asyncio.timeout(self.timeout):
                result = await self._operation(await _read(reader))
                await _write(
                    writer, {"binding": asdict(self.binding), "result": result}
                )
        except (
            OSError,
            EOFError,
            ValueError,
            TypeError,
            KeyError,
            OwnerRuntimeError,
            TimeoutError,
        ):
            # Never signal a confirmed miss after an ambiguous transport failure.
            pass
        finally:
            writer.close()
            self.connections.discard(this)
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def close(self):
        try:
            if self.server is not None:
                self.server.close()
                await self.server.wait_closed()
            tasks = list(self.connections)
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await self.runtime.close()
        finally:
            try:
                st = self.path.lstat()
                if stat.S_ISSOCK(st.st_mode) and (st.st_dev, st.st_ino) == self._inode:
                    self.path.unlink()
            except FileNotFoundError:
                pass


class ManagedEngineOwner:
    def __init__(self, binding: Binding, path, launch_uid, *, timeout=4):
        self.path = _private_path(path, launch_uid)
        self.uid = launch_uid
        self.binding = binding
        self.timeout = timeout
        self.leases = {}

    async def _call(self, op, attempt, **kwargs):
        async with asyncio.timeout(self.timeout):
            st = self.path.lstat()
            if (
                st.st_uid != self.uid
                or st.st_mode & 0o077
                or not stat.S_ISSOCK(st.st_mode)
            ):
                raise OwnerRuntimeError("unexpected native management socket")
            reader, writer = await asyncio.open_unix_connection(self.path)
            try:
                _peer(writer, self.uid)
                await _write(
                    writer,
                    {
                        "op": op,
                        "binding": asdict(self.binding),
                        "attempt": attempt,
                        **kwargs,
                    },
                )
                response = await _read(reader)
                if (
                    not isinstance(response, dict)
                    or response.get("binding") != asdict(self.binding)
                    or type(response.get("result")) is not dict
                ):
                    raise OwnerRuntimeError("unexpected native launch reply")
                return response["result"]
            except (OSError, EOFError, ValueError, TypeError, KeyError) as exc:
                raise OwnerRuntimeError(
                    "native management operation not confirmed"
                ) from exc
            finally:
                writer.close()
                await writer.wait_closed()

    async def probe(self):
        from uuid import uuid4

        status = await self._call("probe", uuid4().hex)
        if status != {
            "attached": True,
            "epoch": self.binding.epoch,
            "ranks": self.binding.ranks,
        }:
            raise OwnerRuntimeError("native frontend is not attached to this launch")

    async def hold(self, attempt, token_ids, max_tokens):
        if attempt in self.leases:
            raise OwnerRuntimeError("native attempt already exists")
        self.leases[attempt] = None  # cleanup also works before a reply is received
        reply = await self._call(
            "hold", attempt, token_ids=list(token_ids), max_tokens=max_tokens
        )
        if reply == {"status": "miss"}:
            return None
        if (
            reply.get("attempt") != attempt
            or reply.get("owner_epoch") != self.binding.epoch
        ):
            raise OwnerRuntimeError("unexpected native reservation")
        self.leases[attempt] = (reply["reservation"], reply["native_id"])
        return NativePin(reply["native_id"], reply["tokens"])

    async def resume(self, attempt, native_id):
        lease, owned_native = self.leases[attempt]
        if owned_native != native_id:
            raise OwnerRuntimeError("wrong native request")
        result = await self._call("resume", attempt, lease=lease)
        checked = result["checked"]
        if (
            checked.get("native_id") != native_id
            or checked.get("attempt") != attempt
            or checked.get("owner_epoch") != self.binding.epoch
            or checked.get("reservation") != lease
        ):
            raise OwnerRuntimeError("unexpected native readback")
        return NativePrefill(
            tuple(NativeReadback(**shard) for shard in result["readbacks"]),
            checked["transport_handle"],
        )

    async def abort(self, attempt):
        state = self.leases.get(attempt)
        reply = await self._call("abort", attempt, lease=state[0] if state else None)
        if reply != {"released": True}:
            raise OwnerRuntimeError("native management cleanup unconfirmed")
        self.leases.pop(attempt, None)


@asynccontextmanager
async def install_managed_frontend(binding, path, launch_uid, vllm_config, construct):
    """Explicit managed engine process hook, never called by normal launches."""
    from gpustack.native_prefill.bootstrap033 import ManagedEngineBootstrap

    bootstrap = ManagedEngineBootstrap(binding)
    try:
        owner = bootstrap.build(vllm_config, construct)
        service = EngineManagementServer(binding, owner, path, launch_uid)
        await service.start()
        try:
            yield service
        finally:
            # Abort real held requests before shutting down the owned engine.
            await service.close()
    finally:
        bootstrap.close()


def _worker_runtime(manager, binding):
    if manager._worker_id != binding.worker_id:
        raise OwnerRuntimeError("model deployment belongs to another Worker")
    runtime = getattr(manager, "prefill_owner_runtime", None)
    if not isinstance(runtime, WorkerOwnedPrefillRuntime):
        raise OwnerRuntimeError("worker owner runtime is not explicitly installed")
    return runtime


async def register_worker_engine(manager, binding, path, launch_uid):
    """Invoke only from the existing trusted deployment launch lifecycle."""
    runtime = _worker_runtime(manager, binding)
    row = await asyncio.to_thread(
        manager._clientset.model_instances.get,
        id=binding.instance_id,
        use_cache=False,
    )
    if (
        row is None
        or row.id != binding.instance_id
        or any(
            getattr(row, source) != getattr(binding, target)
            for source, target in (
                ("worker_id", "worker_id"),
                ("pid", "pid"),
                ("restart_count", "restart"),
                ("owner_principal_id", "owner_principal_id"),
                ("model_id", "model_id"),
                ("group_id", "group"),
                ("spec_digest", "spec"),
            )
        )
        or row.role != "prefill"
        or row.state != "running"
        or row.draining_since is not None
    ):
        raise OwnerRuntimeError("current managed Prefill launch does not match")
    try:
        await require_live_pd_role(manager._clientset.model_instances, row)
    except Exception:
        raise OwnerRuntimeError("Assigned PD Prefill is not active") from None
    owner = ManagedEngineOwner(binding, path, launch_uid)
    await owner.probe()
    # The runtime still consults the Worker router's ordinary fresh checks
    # on each later action. This startup check alone is not authorization.
    await runtime.register(binding, owner)


async def unregister_worker_engine(manager, binding):
    """Called before stopping this particular model launch."""
    await _worker_runtime(manager, binding).unregister(binding)
