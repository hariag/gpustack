"""Server-side client for an explicitly installed Worker engine runtime."""

from contextlib import AsyncExitStack, asynccontextmanager
import json
from types import SimpleNamespace
from typing import Any, Awaitable, Callable

import aiohttp

from gpustack.server.prefill_cache_admission import (
    Admission,
    Lease,
    Member,
    PrefillResult,
    Readback,
)
from gpustack.server.worker_request import request_to_worker


class PrefillOwnerProtocolError(Exception):
    pass


async def lookup_registered_worker(member: Member):
    """Resolve only the assigned DB-backed Worker; never a request-supplied URL."""
    from gpustack.schemas.workers import Worker
    from gpustack.server.db import async_session

    async with async_session() as session:
        worker = await Worker.one_by_id(session, member.worker_id, refresh=True)
        if worker is not None:
            session.expunge(worker)
        return worker


class ManagedPrefillOwner:
    def __init__(
        self,
        lookup_worker: Callable[[Member], Awaitable[Any]] | None,
        decode: Callable[[Admission, PrefillResult], Awaitable[Any]],
        *,
        proxy_client,
        no_proxy_client,
    ):
        # lookup_worker must re-read current registered Worker and use its
        # management token; never resolve a target from receipt/body fields.
        self.lookup_worker = lookup_worker or lookup_registered_worker
        self.decode = decode
        self.proxy_client = proxy_client
        self.no_proxy_client = no_proxy_client

    async def _call(self, request, member, action, reservation=None):
        worker = await self.lookup_worker(member)
        if (
            worker is None
            or worker.id != member.worker_id
            or worker.worker_uuid != member.worker_uuid
            or worker.system_principal_id != member.system_principal_id
            or worker.deleted_at is not None
            or worker.unreachable
            or worker.owner_principal_id != request.deployment.principal_id
            or not worker.token
        ):
            raise PrefillOwnerProtocolError("Current Worker registration did not match")
        body = {
            "attempt": request.attempt,
            "owner_principal_id": request.deployment.principal_id,
            "worker_id": member.worker_id,
            "pid": member.pid,
            "restart": member.restart,
            "model_id": request.deployment.model_id,
            "group": request.deployment.group_id,
            "spec": request.deployment.spec_digest,
        }
        if reservation is not None:
            body["lease"] = reservation
        if action == "reserve":
            body.update(token_ids=request.token_ids, max_tokens=request.max_tokens)
        response, data = await request_to_worker(
            worker=worker,
            method="POST",
            path=f"internal/prefill-owner/v1/{member.instance_id}/{action}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            timeout=aiohttp.ClientTimeout(total=2),
            proxy_client=self.proxy_client,
            no_proxy_client=self.no_proxy_client,
            allow_redirects=False,
            raise_on_error=False,
        )
        if response.status in (404, 409) and action in ("reserve", "status"):
            expected = (
                {"detail": "Prefill owner is not enabled here"}
                if response.status == 404
                else {"detail": "Prefill placement changed"}
            )
            if data and json.loads(data) == expected:
                return None
        if response.status != 200 or not data or len(data) > 262144:
            raise PrefillOwnerProtocolError(
                "Worker could not confirm the cache operation"
            )
        try:
            return json.loads(data)
        except (ValueError, TypeError):
            raise PrefillOwnerProtocolError("Worker cache reply was invalid") from None

    async def _release(self, a, member, reservation_state):
        if reservation_state[1]:
            return  # A definite response acknowledged no attempt exists.
        result = await self._call(a, member, "release", reservation_state[0])
        if result != {"released": True}:
            raise PrefillOwnerProtocolError("Worker did not confirm cache cleanup")

    @asynccontextmanager
    async def hold(self, a: Admission):
        choices = []
        async with AsyncExitStack() as stack:
            for member in a.deployment.prefill:
                # Arm cleanup before sending: a timeout can occur after Worker
                # accepted. An attempt-only release must be handled by runtime.
                row = await stack.enter_async_context(AsyncExitStack())
                reservation_state = [None, False]
                row.push_async_callback(self._release, a, member, reservation_state)
                result = await self._call(a, member, "reserve")
                if result is None:
                    reservation_state[1] = True
                    await row.aclose()
                    continue
                if type(result) is not dict:
                    raise PrefillOwnerProtocolError("Worker returned an invalid lease")
                if result == {"status": "miss"}:
                    await row.aclose()
                    continue
                lease = Lease(
                    result["version"],
                    a,
                    member,
                    result["owner_epoch"],
                    result["native_id"],
                    result["reservation"],
                    result["tokens"],
                )
                if (
                    type(lease.version) is not int
                    or lease.version != 1
                    or not all(
                        type(v) is str and v
                        for v in (lease.owner_epoch, lease.native_id, lease.reservation)
                    )
                    or type(lease.tokens) is not int
                    or not 0 < lease.tokens <= len(a.token_ids)
                    or result.get("attempt") != a.attempt
                ):
                    raise PrefillOwnerProtocolError(
                        "Worker returned a mismatched lease"
                    )
                reservation_state[0] = lease.reservation
                choices.append((lease, row))
            if not choices:
                yield None
                return
            winner, winning_row = max(choices, key=lambda item: item[0].tokens)
            for _, row in choices:
                if row is not winning_row:
                    await row.aclose()

            async def resume():
                result = await self._call(
                    a, winner.member, "resume", winner.reservation
                )
                receipt = Readback(
                    result["version"],
                    result["attempt"],
                    winner.member,
                    result["owner_epoch"],
                    result["native_id"],
                    result["reservation"],
                    result["tokens"],
                )
                return PrefillResult(receipt, result["transport_handle"])

            yield SimpleNamespace(lease=winner, resume=resume)

    async def current(self, lease: Lease) -> bool:
        result = await self._call(
            lease.request, lease.member, "status", lease.reservation
        )
        return result == {
            "active": True,
            "version": 1,
            "attempt": lease.request.attempt,
            "owner_epoch": lease.owner_epoch,
            "native_id": lease.native_id,
            "reservation": lease.reservation,
        }
