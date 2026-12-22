"""Standalone Worker-only epoch control routes; not mounted by the stock app."""

from secrets import token_urlsafe
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from gpustack.api.exceptions import ForbiddenException, NotFoundException
from gpustack.schemas.clusters import Cluster
from gpustack.schemas.principals import PrincipalType
from gpustack.schemas.workers import Worker
from gpustack.server.deps import CurrentUserDep, SessionDep
from gpustack.server.organization_gpu_worker_epoch import (
    _active_system_principal,
    confirm_worker_epoch,
    issue_locked_worker_epoch,
)


class EpochProof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    epoch: Annotated[str, Field(min_length=1, max_length=64)]
    challenge: Annotated[str, Field(min_length=1, max_length=64)]


class PrelaunchReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lease_id: Annotated[str, Field(min_length=1, max_length=64)]
    instance_id: Annotated[int, Field(strict=True, gt=0, le=(1 << 63) - 1)]
    allocation_generation: Annotated[int, Field(strict=True, gt=0, le=(1 << 63) - 1)]
    restart_count: Annotated[int, Field(strict=True, ge=0, le=(1 << 63) - 1)]
    model_incarnation: Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


def review_worker_epoch_router(
    *, single_server=False, enrolled_workers=None, authority_available=None
):
    """Only for an explicit isolated single-Server control-plane trial.

    The normal registration route and Worker binary are not changed here.
    No router is constructed for a multi-Server claim or disabled fixture.
    """
    if single_server is not True or not enrolled_workers:
        raise ValueError("Worker epoch review requires a single isolated Server")
    enrolled_workers = dict(enrolled_workers)
    server_boot_id = token_urlsafe(32)
    router = APIRouter(include_in_schema=False)

    async def scoped_worker(user, session):
        if authority_available is not None and not await authority_available():
            raise NotFoundException(message="Worker epoch authority unavailable")
        if (
            user.kind != PrincipalType.SYSTEM
            or user.worker is None
            or user.worker.id not in enrolled_workers
        ):
            raise ForbiddenException(message="Enrolled Worker identity required")
        worker = await Worker.one_by_id(
            session, user.worker.id, for_update=True, refresh=True
        )
        if (
            worker is None
            or worker.deleted_at is not None
            or worker.system_principal_id != user.id
        ):
            raise ForbiddenException(message="Enrolled Worker identity required")
        owner, cluster_id = enrolled_workers[worker.id]
        cluster = await Cluster.one_by_id(session, cluster_id, refresh=True)
        if (
            worker.owner_principal_id != owner
            or worker.cluster_id != cluster_id
            or cluster is None
            or cluster.deleted_at is not None
            or cluster.owner_principal_id != owner
            or not await _active_system_principal(session, user.id)
        ):
            raise ForbiddenException(message="Current Worker enrollment required")
        if session.get_bind().dialect.name != "postgresql":
            raise NotFoundException(message="Worker epoch review unavailable")
        return worker

    @router.post("/begin")
    async def begin(user: CurrentUserDep, session: SessionDep):
        worker = await scoped_worker(user, session)
        pending = await issue_locked_worker_epoch(
            session, worker, server_boot_id=server_boot_id
        )
        await session.commit()
        return pending

    @router.post("/confirm")
    async def confirm(proof: EpochProof, user: CurrentUserDep, session: SessionDep):
        await scoped_worker(user, session)
        if not await confirm_worker_epoch(
            session, authenticated_actor=user, epoch=proof.epoch,
            challenge=proof.challenge, server_boot_id=server_boot_id,
        ):
            raise ForbiddenException(message="Current Worker epoch proof required")
        await session.commit()
        return {"confirmed": True}

    @router.post("/prelaunch")
    async def prelaunch(proof: PrelaunchReview, user: CurrentUserDep, session: SessionDep):
        # Unlike /begin and /confirm this path may validate multiple Workers.
        # Do not take one Worker row out of order before the full Worker lock.
        if (
            authority_available is None
            or not await authority_available()
            or user.kind != PrincipalType.SYSTEM
            or user.worker is None
            or enrolled_workers.get(user.worker.id)
            != (user.worker.owner_principal_id, user.worker.cluster_id)
        ):
            raise ForbiddenException(message="Current enrolled Worker authority required")
        from gpustack.scheduler.organization_gpu_launch_plan import RequestedStart
        from gpustack.server.organization_gpu_launch_review import verify_gpu_worker_prelaunch

        requested = RequestedStart(
            proof.instance_id, proof.allocation_generation, proof.restart_count,
            proof.model_incarnation,
        )
        try:
            await verify_gpu_worker_prelaunch(
                session, actor=user, server_boot_id=server_boot_id,
                lease_id=proof.lease_id, request=requested,
            )
        except ValueError:
            raise ForbiddenException(message="Protected Worker launch plan denied") from None
        # No credential, transferable permit, or device details in the response.
        return {"approved": True}

    return router
