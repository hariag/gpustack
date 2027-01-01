"""Asynchronous direct-server video jobs. The ledger pins the creator and engine."""

import json
import re
import time
from contextlib import aclosing
from uuid import uuid4

import aiohttp
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from sqlmodel import select

from tokenflash.api.exceptions import NotFoundException, ServiceUnavailableException
from tokenflash.api.responses import StreamingResponseWithStatusCode
from tokenflash.gateway.utils import model_instance_prefix, router_header_key
from tokenflash.routes import openai
from tokenflash.schemas.models import ModelInstance
from tokenflash.schemas.videos import (
    VIDEO_JOB_KEY_MAX_LEN,
    VIDEO_JOB_STATUS_CANCELLED,
    VIDEO_JOB_STATUS_FAILED,
    VideoUsageJob,
)
from tokenflash.server.db import async_session
from tokenflash.server.deps import CurrentUserDep, TenantContextDep
from tokenflash.server.metrics_collector import (
    _mark_video_job_delivered,
    reconcile_video_job_completion,
    reconcile_video_job_termination,
)
from tokenflash.server.services import ModelRouteService, UserService
from tokenflash.server.video_usage_reconciler import (
    _is_safe_origin_job_id,
    parse_upstream_video_status,
)
from tokenflash.server.worker_request import (
    get_worker_http_clients,
    request_to_worker,
    stream_to_worker,
)

router = APIRouter()
_PUBLIC_ID = re.compile(r"video_[a-f0-9]{32}")


def _missing():
    return NotFoundException(message="Video not found", is_openai_exception=True)


def _unavailable():
    return ServiceUnavailableException(
        message="Video engine unavailable", is_openai_exception=True
    )


def _identity(request, user, ctx):
    key = getattr(request.state, "api_key", None)
    owner = ctx.current_principal_id
    return user.id, getattr(key, "access_key", None), str(owner) if owner else None


def _check_owner(job, identity):
    if (
        not job
        or not job.user_id
        or (job.user_id, job.access_key, job.organization_id) != identity
        or not _is_safe_origin_job_id(job.origin_job_id or "")
    ):
        raise _missing()


def _decode(payload):
    try:
        parsed = json.loads(payload)
    except (TypeError, ValueError, RecursionError) as exc:
        raise _unavailable() from exc
    if not isinstance(parsed, dict):
        raise _unavailable()
    return parsed


def _public_job(data, video_id, status_code):
    return JSONResponse(
        {**data, "id": video_id},
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/videos")
async def create_video(request: Request, user: CurrentUserDep, ctx: TenantContextDep):
    # The ordinary proxy enforces route ACLs, IP policy, limits and quota and
    # selects the serving replica. Never select a second replica for a poll.
    started = int(time.time() * 1000)
    response = await openai.proxy_request_by_model(request, user)
    if not 200 <= response.status_code < 300:
        return response
    data = _decode(response.body)
    origin = data.get("id")
    if (
        not isinstance(origin, str)
        or len(origin) > VIDEO_JOB_KEY_MAX_LEN
        or not _is_safe_origin_job_id(origin)
    ):
        raise _unavailable()
    public_id = "video_" + uuid4().hex
    uid, access_key, organization_id = _identity(request, user, ctx)
    params = request.state.video_request_params
    model = request.state.model
    job = VideoUsageJob(
        job_key="direct:" + public_id,
        origin_job_id=origin,
        model=request.state.video_route_name,
        model_id=model.id,
        model_instance_id=request.state.video_instance_id,
        model_route_id=request.state.model_route_id,
        cluster_id=model.cluster_id,
        user_id=uid,
        access_key=access_key,
        organization_id=organization_id,
        request_id=getattr(request.state, "inference_request_id", None),
        request_path=request.url.path,
        requested_count=params.count,
        requested_duration_ms=params.duration_ms,
        requested_width=params.width,
        requested_height=params.height,
        started_at=started,
    )
    async with async_session() as session:
        session.add(job)
        await session.commit()
    return _public_job(data, public_id, response.status_code)


async def _authorized_engine(request, video_id, user, ctx):
    if not _PUBLIC_ID.fullmatch(video_id):
        raise _missing()
    async with async_session() as session:
        job = (
            await session.exec(
                select(VideoUsageJob).where(
                    VideoUsageJob.job_key == "direct:" + video_id
                )
            )
        ).one_or_none()
        _check_owner(job, _identity(request, user, ctx))
        api_key = getattr(request.state, "api_key", None)
        if not await UserService(session).model_allowed_for_user(
            model_name=job.model, user_id=user.id, api_key=api_key
        ):
            raise _missing()
        routes = ModelRouteService(session)
        route = await routes.get_by_name(job.model)
        if not route or route.id != job.model_route_id:
            raise _missing()
        openai.check_proxy_ip(request, route)
        targets = await routes.resolve_route_targets(job.model)
        if not any(target.model_id == job.model_id for target in targets):
            raise _missing()
        openai._check_assistant_deployment(request, targets)
        instance = await session.get(ModelInstance, job.model_instance_id)
        if (
            not instance
            or instance.deleted_at
            or instance.model_id != job.model_id
            or instance.cluster_id != job.cluster_id
        ):
            raise _missing()
        workers = await openai._proxy_endpoint_workers(session, [instance])
        endpoints = openai._proxy_endpoints(instance, workers)
        if len(endpoints) != 1:
            raise _unavailable()
        rank = endpoints[0]
        worker_id = rank.worker_id if rank else instance.worker_id
        registry = rank.registry_name if rank else model_instance_prefix(instance)
        worker = await openai._get_dispatch_worker(session, worker_id)
        if not worker or worker.deleted_at:
            raise _unavailable()
    proxy, direct = get_worker_http_clients(request.app.state)
    return job, dict(
        worker=worker,
        method=request.method,
        path="v1/videos/" + job.origin_job_id,
        headers={router_header_key: f"{registry}.static"},
        proxy_client=proxy,
        no_proxy_client=direct,
        timeout=openai._proxy_timeout(),
    )


async def _settle(job, payload):
    # Reuse the leader reconciler's atomic transition. Polling, a download
    # and a background sweep may all observe the same completion.
    state, metric, at = parse_upstream_video_status(payload, job)
    if metric is not None:
        await reconcile_video_job_completion(job.job_key, metric)
    elif state in ("failed", "error"):
        await reconcile_video_job_termination(job.job_key, VIDEO_JOB_STATUS_FAILED, at)
    elif state in ("cancelled", "canceled"):
        await reconcile_video_job_termination(
            job.job_key, VIDEO_JOB_STATUS_CANCELLED, at
        )


@router.get("/videos/{video_id}")
@router.delete("/videos/{video_id}")
async def video_status(
    request: Request, video_id: str, user: CurrentUserDep, ctx: TenantContextDep
):
    job, options = await _authorized_engine(request, video_id, user, ctx)
    try:
        response, body = await request_to_worker(**options, raise_on_error=False)
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise _unavailable() from exc
    if response.status == 404:
        raise _missing()
    if not body:
        return Response(status_code=response.status)
    payload = _decode(body)
    if payload.get("id") not in (None, job.origin_job_id):
        raise _unavailable()
    if request.method == "GET" and payload.get("id") == job.origin_job_id:
        await _settle(job, payload)
    return _public_job(payload, video_id, response.status)


@router.get("/videos/{video_id}/content")
async def download_video(
    request: Request, video_id: str, user: CurrentUserDep, ctx: TenantContextDep
):
    job, options = await _authorized_engine(request, video_id, user, ctx)
    options["path"] += "/content"

    async def chunks():
        delivered = False
        async with aclosing(stream_to_worker(**options, raw=True)) as stream:
            async for data, metadata, status in stream:
                headers = {k.lower(): v for k, v in metadata.items()}
                kind = headers.get("content-type", "application/octet-stream")
                delivered = (
                    status == 200
                    and bool(data)
                    and (
                        kind.startswith("video/") or kind == "application/octet-stream"
                    )
                )
                # Do not pass through engine cookies, redirects or paths.
                yield data, {
                    "content-type": kind if delivered else "application/octet-stream",
                    "cache-control": "private, no-store",
                    "x-content-type-options": "nosniff",
                    "content-disposition": f'attachment; filename="{video_id}.mp4"',
                }, status
        if delivered:
            async with async_session() as session:
                await _mark_video_job_delivered(session, job.job_key)

    return StreamingResponseWithStatusCode(chunks(), media_type="video/mp4")
