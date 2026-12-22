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

    return router
