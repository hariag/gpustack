import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace as Obj

import pytest

from gpustack.server.prefill_cache_admission import (
    CacheRetrieveUnconfirmed,
    CacheUnavailable,
    Lease,
    PrefillAdmissionAdapter,
    PrefillResult,
    Readback,
    authorized_deployment,
)


def deployment(*, tenant=12, outsider=None, rotation=False):
    def instance(i, role, **kwargs):
        base = dict(
            id=i,
            worker_id=i,
            cluster_id=5,
            owner_principal_id=12,
            model_id=4,
            model_name="stable",
            pid=100 + i,
            restart_count=(2 if rotation else 1),
            role=role,
            group_id="group",
            spec_digest="current",
            deleted_at=None,
            draining_since=None,
            state="running",
        )
        return Obj(**(base | kwargs))

    rows = [
        instance(1, "router"),
        instance(2, "prefill"),
        instance(3, "decode"),
        instance(4, "prefill", **(outsider or {"group_id": "other"})),
    ]
    workers = {
        i: Obj(
            id=i,
            worker_uuid=f"w{i}",
            system_principal_id=500 + i,
            cluster_id=5,
            owner_principal_id=12,
            state="ready",
            unreachable=False,
            deleted_at=None,
        )
        for i in range(1, 5)
    }
    user = Obj(id=20)
    return authorized_deployment(
        Obj(current_principal_id=tenant, user=user, org_role="member"),
        user,
        Obj(id=13, owner_principal_id=12),
        Obj(id=4, owner_principal_id=12),
        rows[0],
        rows,
        worker_for=workers.get,
    )


BODY = dict(model="scope/stable", prompt=[1, 2, 3], max_tokens=2, temperature=0)


class Worker:
    def __init__(self, mode):
        self.mode = mode
        self.trace = []
        self.entered = asyncio.Event()

    @asynccontextmanager
    async def hold(self, a):
        self.trace.append("held")
        try:
            if self.mode == "unknown":
                raise CacheUnavailable
            native = "native"
            route = a.deployment.prefill[0]
            lease = Lease(1, a, route, "epoch", native, "owned", 2)
            if self.mode == "other-model":
                lease = replace(
                    lease,
                    request=replace(a, deployment=replace(a.deployment, model_id=9)),
                )

            async def resume():
                self.trace.append("resume")
                self.entered.set()
                if self.mode == "cancel":
                    await asyncio.Event().wait()
                receipt = Readback(
                    1,
                    a.attempt,
                    route,
                    "epoch",
                    "other" if self.mode == "wrong-native" else native,
                    "owned",
                    2,
                )
                return PrefillResult(receipt, object())

            yield Obj(lease=lease, resume=resume)
        finally:
            self.trace.append("release")

    async def current(self, lease):
        return self.mode != "old-epoch" and not (
            self.mode == "restart-after" and "resume" in self.trace
        )

    async def decode(self, request, stage):
        self.trace.append("decode")
        return ("existing-response", b"body")

    async def original(self):
        self.trace.append("original")
        return ("fallback", b"body")


@pytest.mark.parametrize(
    "bad",
    [
        {"owner_principal_id": 99},
        {"model_id": 9},
        {"group_id": "other"},
        {"spec_digest": "stale"},
        {"state": "error"},
    ],
)
def test_deployment_rejects_foreign_or_unready_members(bad):
    assert [p.instance_id for p in deployment(outsider=bad).prefill] == [2]
    assert deployment(tenant=99) is None
    assert deployment(rotation=True).prefill[0].restart == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["unknown", "old-epoch", "other-model"])
async def test_pre_dispatch_unavailable_uses_baseline_after_release(mode):
    backend = Worker(mode)
    app = PrefillAdmissionAdapter(backend, enabled=True)
    assert await app.send(app.request(deployment(), BODY), backend.original) == (
        "fallback",
        b"body",
    )
    assert backend.trace == ["held", "release", "original"]


@pytest.mark.asyncio
async def test_default_disabled_or_unsupported_input_keeps_baseline():
    backend = Worker("good")
    disabled = PrefillAdmissionAdapter(backend)
    assert disabled.request(deployment(), BODY) is None
    app = replace(disabled, enabled=True)
    for extra in (
        {"prompt": ["a"]},
        {"stream": True},
        {"kv_transfer_params": {}},
        {"owner_epoch": "arbitrary"},
        {"temperature": 0.5},
    ):
        assert app.request(deployment(), BODY | extra) is None
    assert await app.send(None, backend.original) == ("fallback", b"body")
    assert backend.trace == ["original"]


@pytest.mark.asyncio
async def test_same_request_receipt_opens_only_existing_decode():
    backend = Worker("good")
    app = PrefillAdmissionAdapter(backend, enabled=True)
    assert await app.send(app.request(deployment(), BODY), backend.original) == (
        "existing-response",
        b"body",
    )
    assert backend.trace == ["held", "resume", "decode", "release"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["wrong-native", "restart-after"])
async def test_guarded_failure_never_opens_decode_or_replays_request(mode):
    backend = Worker(mode)
    app = PrefillAdmissionAdapter(backend, enabled=True)
    with pytest.raises(CacheRetrieveUnconfirmed):
        await app.send(app.request(deployment(), BODY), backend.original)
    assert backend.trace == ["held", "resume", "release"]


@pytest.mark.asyncio
async def test_disconnect_cancellation_releases_owner_without_decode_or_fallback():
    backend = Worker("cancel")
    app = PrefillAdmissionAdapter(backend, enabled=True)
    task = asyncio.create_task(
        app.send(app.request(deployment(), BODY), backend.original)
    )
    await backend.entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert backend.trace == ["held", "resume", "release"]
