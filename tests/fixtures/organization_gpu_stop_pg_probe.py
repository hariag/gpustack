import asyncio
from dataclasses import replace

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from gpustack.scheduler.organization_gpu_launch_plan import RuntimeGPU, RuntimeMember, RuntimePlacement
from gpustack.server.organization_gpu_footprint import DeviceClaim, PlacementMember
from gpustack.server.organization_gpu_launch_seal import persist_launch_seal, read_active_launch_seal
from gpustack.server.organization_gpu_policy import write_gpu_policy
from gpustack.server.organization_gpu_reservation import LockedMember, LockedPlacement, lease, reserve_locked_gpu_placement
from gpustack.server.organization_gpu_stop import (
    GPUStopResult, ObjectAbsence, RuntimeObject, VerifiedStop,
    freeze_gpu_stop, is_gpu_stop_frozen, release_frozen_gpu_stop, stop_fence,
)
from alembic.migration import MigrationContext
from alembic.operations import Operations
from pathlib import Path
import runpy


def migrate(conn):
    with Operations.context(MigrationContext.configure(conn)):
        for revision in ("c4fd021faf10", "ad2c4b9e71d3", "c8d3c64b91f2"):
            path = next(Path("/state/source/gpustack/migrations/versions").glob(f"*{revision}*"))
            runpy.run_path(str(path))["upgrade"]()


WAIT = GPUStopResult.WAITING
G = 1 << 30


async def main():
    engine = create_async_engine("postgresql+asyncpg://qa_local@127.0.0.1:55432/postgres")
    async with engine.begin() as conn:
        await conn.run_sync(migrate)
    S = async_sessionmaker(engine)
    claims, members = [], []
    for iid, wid, role in ((11, 3, "prefill"), (12, 4, "prefill"), (13, 5, "decode")):
        footprint = PlacementMember(
            iid, 1, (DeviceClaim(wid, f"epoch-{wid}", f"gpu-{wid}", G, 8*G),),
            False, False, False,
        )
        claims.append(LockedMember(footprint, wid, f"epoch-{wid}"))
        members.append(RuntimeMember(
            iid, 1, 0, "review-model", role, wid,
            (RuntimeGPU(wid, f"epoch-{wid}", f"gpu-{wid}", G),),
        ))
    async with S.begin() as s:
        for org in (7, 8):
            assert await write_gpu_policy(s, org_id=org, actor_id=2, expected_revision=0, limit_bytes=3*G)
            scoped_claims = tuple(replace(c, footprint=replace(c.footprint, instance_id=c.footprint.instance_id+20*(org-7))) for c in claims)
            scoped_members = tuple(replace(m, instance_id=m.instance_id+20*(org-7)) for m in members)
            plan = LockedPlacement(org, 20, 9, "pd", frozenset(m.instance_id for m in scoped_members), scoped_claims)
            assert (await reserve_locked_gpu_placement(s, plan)).value == "reserved"
            await persist_launch_seal(s, RuntimePlacement(org, 9, 20, "pd", scoped_members, 3*G))
    async with S.begin() as s:
        assert await release_frozen_gpu_stop(s, org_id=7, lease_id="pd", fence_id="unknown") == WAIT
        assert await read_active_launch_seal(s, organization_id=7, lease_id="pd")
        assert not await is_gpu_stop_frozen(s, org_id=7, lease_id="pd")
    async def freeze():
        async with S.begin() as s:
            return await freeze_gpu_stop(s, org_id=7, lease_id="pd")
    first, second = await asyncio.gather(freeze(), freeze())
    assert first == second
    async with S.begin() as s:
        assert await read_active_launch_seal(s, organization_id=7, lease_id="pd")
        assert await is_gpu_stop_frozen(s, org_id=7, lease_id="pd")
        assert not await is_gpu_stop_frozen(s, org_id=8, lease_id="pd")
    async def attempt(kind):
        async def verifier(sess, fence_id, roster):
            assert sess.in_transaction()
            objs = tuple(RuntimeObject(m, f"daemon-{m.worker_id}", f"object-{i}") for i,m in enumerate(roster))
            good = VerifiedStop(objs, tuple(
                ObjectAbsence(o, fence_id, f"receipt-{i}") for i,o in enumerate(objs)
            ), tuple((m.worker_id, m.worker_epoch) for m in roster))
            if kind == "partial":
                return replace(good, observed_absent=good.observed_absent[:-1])
            if kind == "late":
                return replace(good, launched_objects=objs+(RuntimeObject(roster[0], "daemon-3", "late"),))
            if kind == "stale":
                return replace(good, current_worker_epochs=((3,"newer"),)+good.current_worker_epochs[1:])
            if kind == "wrong-fence":
                return replace(good, observed_absent=(replace(good.observed_absent[0], fence_id="old"),)+good.observed_absent[1:])
            return good
        async with S.begin() as s:
            result = await release_frozen_gpu_stop(
                s, org_id=7, lease_id="pd", fence_id=first,
                verify_stop=None if kind == "missing" else verifier,
            )
            if kind == "rollback":
                assert result == GPUStopResult.RELEASED
                raise RuntimeError("fixture rollback")
            return result
    for kind in ("missing", "partial", "late", "stale", "wrong-fence"):
        assert await attempt(kind) == WAIT
    try:
        await attempt("rollback")
    except RuntimeError as exc:
        assert str(exc) == "fixture rollback"
    async with S.begin() as s:
        assert (await s.execute(sa.select(lease.c.released_at).where(lease.c.org_id == 7))).scalar_one() is None
        assert (await s.execute(sa.select(stop_fence.c.receipt))).scalar_one() is None
    results = await asyncio.gather(attempt("ok"), attempt("ok"))
    assert set(results) == {GPUStopResult.RELEASED, GPUStopResult.REPLAY}
    async with S.begin() as s:
        a, b = (await s.execute(sa.select(lease.c.released_at).order_by(lease.c.org_id))).scalars().all()
        assert a is not None and b is None
        complete, evidence = (await s.execute(sa.select(stop_fence.c.completed_at, stop_fence.c.receipt))).one()
        assert complete == a and len(evidence["observations"]) == 3
        assert await read_active_launch_seal(s, organization_id=7, lease_id="pd") is None
    await engine.dispose()
    print("GPU_STOP_PG freeze_concurrent_once=yes pending_retains_bytes=yes late_preflight_fence=yes no_proof_partial_stale_wrong_fence_late_object_refused=yes whole_pd_once=yes rollback_both_rows=yes cross_org_isolated=yes synthetic_runtime_evidence_only=yes")


if __name__ == "__main__":
    asyncio.run(main())
