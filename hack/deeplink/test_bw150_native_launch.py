"""Current locked generation and actual Native WorkloadPlan role contract."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession
from gpustack.schemas.deeplink_local_launch import (
    BW150LocalRuntimeArtifact,
    BW150RolePorts,
)
from gpustack.schemas.workers import Worker, WorkerStateEnum, WorkerStatus
from gpustack.server.deeplink_inventory_generation import (
    accept_generation,
    rotate_generation,
)
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    profile_digest,
)
from gpustack.server.pd.deeplink_native_binding import resolve_native_bw150_role_pair
from gpustack.worker.backends.deeplink_bw150 import (
    native_bw150_role_workload,
    verify_local_image_config,
)
from hack.deeplink.test_bw150_local_pd import fixtures
from hack.deeplink.test_bw150_native_inventory import sample


@pytest_asyncio.fixture
async def db():
    from importlib import import_module
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.execute(sa.text("CREATE TABLE workers (id INTEGER PRIMARY KEY)"))
        await conn.execute(sa.text("INSERT INTO workers VALUES (73)"))

        def migrate(connection):
            revision = import_module(
                "gpustack.migrations.versions.2026_12_22_0920-9299d1f807ab_native_inventory_generation"
            )
            with Operations.context(MigrationContext.configure(connection)):
                revision.upgrade()

        await conn.run_sync(migrate)
    yield engine
    await engine.dispose()


def setup(profile):
    return BW150LocalRuntimeArtifact(
        profile_digest=profile_digest(profile),
        base_manifest=profile.prefill.image,
        image_config_digest="sha256:" + "a" * 64,
        role_program_digest="sha256:" + "b" * 64,
        native_lmcache_digest="sha256:" + "c" * 64,
        input_tree_digest="sha256:" + "d" * 64,
    )


async def current(db, monkeypatch):
    now = datetime.now(timezone.utc)
    inv = sample()
    async with AsyncSession(db) as s:
        await rotate_generation(s, 73, "a" * 64)
        receipt = await accept_generation(s, 73, "a" * 64, 1, inv)
        await s.commit()
    inv = inv.model_copy(
        update={
            "worker_id": 73,
            "worker_uuid": "test-worker",
            "server_generation": uuid4(),
            "server_received_at": now,
            "server_sequence": receipt.sequence,
        }
    )
    from uuid import UUID

    inv = inv.model_copy(update={"server_generation": UUID(receipt.generation)})
    w = SimpleNamespace(
        id=73,
        deleted_at=None,
        cluster_id=8,
        owner_principal_id=4,
        state=WorkerStateEnum.READY,
        worker_uuid="test-worker",
        status=WorkerStatus(
            native_bw150_inventory=inv, native_inventory_received_at=now
        ),
    )
    lock = AsyncMock(return_value=w)
    monkeypatch.setattr(Worker, "one_by_id", lock)
    p, *_ = fixtures()
    a = setup(p)
    k = dict(
        worker_id=73,
        cluster_id=8,
        owner_principal_id=4,
        prefill_index=0,
        decode_index=1,
        reviewed_artifacts=(a,),
        now=now,
    )
    return p, a, w, lock, k


@pytest.mark.asyncio
async def test_current_native_pair_and_exact_workload(db, monkeypatch):
    p, a, w, lock, k = await current(db, monkeypatch)
    async with AsyncSession(db) as s:
        bound = await resolve_native_bw150_role_pair(s, p, **k)
    assert lock.await_args.kwargs == {"for_update": True, "refresh": True}
    assert bound.prefill.device.gpu_index == 0 and bound.decode.device.gpu_index == 1
    for role in (bound.prefill, bound.decode):
        with pytest.raises(ValueError, match="disabled"):
            native_bw150_role_workload(
                role,
                name="dot-bw150-test",
                model_host_path="/mnt/models/qwen",
                served_model="qwen",
                ports=BW150RolePorts(
                    api=20001, nixl=20002, lmcache=20003, lmcache_http=20004
                ),
            )
        plan = native_bw150_role_workload(
            role,
            name="dot-bw150-test",
            model_host_path="/mnt/models/qwen",
            served_model="qwen",
            ports=BW150RolePorts(
                api=20001, nixl=20002, lmcache=20003, lmcache_http=20004
            ),
            allow_privileged_lab=True,
        )
        c = plan.containers[0]
        assert c.image == a.image_config_digest and str(c.image_pull_policy) == "Never"
        assert c.resources["hygon.com/devices"] == str(role.device.gpu_index)
        assert plan.shm_size == 4 * (1 << 30)
        assert c.execution.args[:5] == [
            role.device.gpu_uuid,
            role.device.pci_bdf,
            a.role_program_digest,
            str(role.device.gpu_index),
            role.role,
        ]
        assert "--host" in c.execution.args and "127.0.0.1" in c.execution.args
        verify_local_image_config(
            role,
            a.image_config_digest,
            {"org.opencontainers.image.base.digest": p.prefill.image.rsplit("@", 1)[1]},
        )
        with pytest.raises(ValueError, match="reviewed artifact"):
            verify_local_image_config(
                role,
                "sha256:" + "e" * 64,
                {
                    "org.opencontainers.image.base.digest": p.prefill.image.rsplit(
                        "@", 1
                    )[1]
                },
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        "scope",
        "worker",
        "expired",
        "same-index",
        "no-artifact",
        "ambiguous-artifact",
        "old-generation",
        "sequence",
        "process",
        "no-receipt",
        "unknown-index",
    ],
)
async def test_native_binding_rejects_invalid(db, monkeypatch, failure):
    p, a, w, lock, k = await current(db, monkeypatch)
    if failure == "scope":
        k["owner_principal_id"] = 9
    if failure == "worker":
        w.state = WorkerStateEnum.NOT_READY
    if failure == "expired":
        k["now"] = k["now"] + timedelta(minutes=6)
    if failure == "same-index":
        k["decode_index"] = 0
    if failure == "no-artifact":
        k["reviewed_artifacts"] = ()
    if failure == "ambiguous-artifact":
        k["reviewed_artifacts"] = (a, a)
    if failure == "old-generation":
        async with AsyncSession(db) as s:
            await rotate_generation(s, 73, "b" * 64)
            await s.commit()
    if failure == "sequence":
        w.status.native_bw150_inventory = w.status.native_bw150_inventory.model_copy(
            update={"server_sequence": 2}
        )
    if failure == "process":
        w.status.native_bw150_inventory = w.status.native_bw150_inventory.model_copy(
            update={"process_incarnation": uuid4()}
        )
    if failure == "no-receipt":
        w.status.native_bw150_inventory = None
    if failure == "unknown-index":
        k["decode_index"] = 3
    async with AsyncSession(db) as s:
        with pytest.raises(DeepLinkArtifactMismatch):
            await resolve_native_bw150_role_pair(s, p, **k)
