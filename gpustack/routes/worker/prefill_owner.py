"""Private authenticated owner lifecycle; disabled without an installed engine provider."""

import asyncio
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from gpustack.api.auth import worker_auth
from gpustack.api.exceptions import ConflictException, ForbiddenException, NotFoundException
from gpustack.native_prefill.active_authority import require_live_pd_role
from gpustack.prefill_owner_runtime import NativeOwnerNotInstalled


PREFIX = "/internal/prefill-owner/v1"
router = APIRouter(dependencies=[Depends(worker_auth)], include_in_schema=False)


class OwnerCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    attempt: str = Field(pattern=r"^[0-9a-f]{32}$")
    owner_principal_id: int = Field(gt=0)
    worker_id: int = Field(gt=0)
    pid: int = Field(gt=0)
    restart: int = Field(ge=0)
    model_id: int = Field(gt=0)
    group: str = Field(min_length=1, max_length=200)
    spec: str = Field(min_length=1, max_length=200)
    token_ids: list[Annotated[int, Field(ge=0, lt=2**31)]] | None = Field(
        default=None, min_length=1, max_length=65536
    )
    max_tokens: int | None = Field(default=None, gt=0, le=65536)
    lease: str | None = Field(default=None, min_length=1, max_length=256)


async def _fresh_instance(manager, instance_id):
    try:
        return await asyncio.to_thread(
            manager._clientset.model_instances.get, id=instance_id, use_cache=False
        )
    except Exception:
        raise HTTPException(503, "Current model placement is unavailable") from None


@router.post(PREFIX + "/{instance_id}/{action}")
async def control(
    request: Request,
    instance_id: int,
    action: Literal["reserve", "status", "resume", "release"],
    command: OwnerCommand,
    authorization: Annotated[str | None, Header()] = None,
):
    # The normal Worker management auth also accepts a cluster bootstrap token.
    # This operation additionally needs this assigned Worker's own bearer token.
    scheme, _, presented = (authorization or "").partition(" ")
    active = request.app.state.token
    bootstrap = getattr(request.app.state.config, "token", None)
    if (
        not active
        or scheme.lower() != "bearer"
        or not presented.isascii()
        or not compare_digest(presented, active)
        or (bootstrap is not None and presented == bootstrap)
    ):
        raise HTTPException(401, "Invalid Worker credentials")
    manager = request.app.state.serve_manager
    runtime = getattr(manager, "prefill_owner_runtime", None)
    if runtime is None or command.worker_id != manager._worker_id:
        raise HTTPException(404, "Prefill owner is not enabled here")
    if action == "reserve":
        if (
            command.token_ids is None
            or command.max_tokens is None
            or command.lease is not None
        ):
            raise HTTPException(422, "Invalid admission request")
    elif command.token_ids is not None or command.max_tokens is not None:
        raise HTTPException(422, "Input cannot change after admission")
    elif action in ("status", "resume") and command.lease is None:
        raise HTTPException(422, "Reservation is required")
    if action == "release":
        # TLS/tunnel authentication and runtime receipt identity still apply.
        # Do not require a live deployment for cleanup after replacement;
        # the engine runtime must match the recorded old attempt and owner.
        return await runtime.release(instance_id, command)
    instance = await _fresh_instance(manager, instance_id)
    if (
        instance is None
        or instance.id != instance_id
        or instance.draining_since is not None
        or instance.state != "running"
        or instance.role != "prefill"
        or instance.worker_id != manager._worker_id
        or instance.pid != command.pid
        or instance.restart_count != command.restart
        or instance.owner_principal_id != command.owner_principal_id
        or instance.model_id != command.model_id
        or instance.group_id != command.group
        or instance.spec_digest != command.spec
    ):
        raise HTTPException(409, "Prefill placement changed")
    try:
        await require_live_pd_role(manager._clientset.model_instances, instance)
    except (ConflictException, ForbiddenException, NotFoundException, ValueError):
        raise HTTPException(409, "Prefill placement changed") from None
    except Exception:
        raise HTTPException(503, "Current model placement is unavailable") from None
    if action == "reserve":
        try:
            return await runtime.reserve(instance_id, command)
        except NativeOwnerNotInstalled:
            raise HTTPException(404, "Prefill owner is not enabled here") from None
    if action == "status":
        return await runtime.status(instance_id, command)
    return await runtime.resume(instance_id, command)
