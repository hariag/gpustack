"""Optional private Worker control plane; never mounted on Server ingress."""

import logging
from hmac import compare_digest

from fastapi import APIRouter, Depends, Request

from gpustack.api.auth import worker_proxy_auth
from gpustack.api.exceptions import NotFoundException, ServiceUnavailableException
from gpustack.worker.workspace_remote_prepare import (
    PrepareReason,
    PrepareStage,
    RemotePrepareUnavailable,
    WorkerWorkspaceRemotePrepare,
    WorkspacePrepareFrame,
)

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(worker_proxy_auth)])


@router.post("/v2/workspace-worker/prepare", include_in_schema=False)
async def prepare_workspace_worker_call(
    frame: WorkspacePrepareFrame, request: Request
) -> dict:
    service = getattr(request.app.state, "workspace_remote_prepare", None)
    if type(service) is not WorkerWorkspaceRemotePrepare:
        raise NotFoundException(message="Worker operation is not enabled")
    token = request.app.state.token
    raw_auth = request.headers.get("authorization", "")
    if not token or not compare_digest(raw_auth.encode(), ("Bearer " + token).encode()):
        raise NotFoundException(message="Worker operation is not enabled")
    endpoint = request.app.state.get_instance_endpoint_by_model_instance_id(
        frame.instance_id,
        model_id=frame.model_id,
        dp_rank=None,
    )
    if endpoint is None or endpoint.worker_id != frame.worker_id:
        raise NotFoundException(message="Worker instance is not available")
    try:
        return await service.prepare(
            frame, endpoint, client=request.app.state.http_client_no_proxy
        )
    except (RemotePrepareUnavailable, OSError, ValueError) as exc:
        if isinstance(exc, RemotePrepareUnavailable):
            stage, reason, upstream_status = exc.stage, exc.reason, exc.upstream_status
        else:
            stage, reason, upstream_status = (
                PrepareStage.INTERNAL,
                PrepareReason.IO,
                None,
            )
        # Only server-generated correlation UUIDs and bounded policy enums.
        # Do not attach exception causes, URLs, prompts, replies or headers.
        logger.warning(
            "workspace_prepare_rejected operation=%s attempt=%s stage=%s reason=%s upstream_status=%s",
            frame.operation.hex,
            frame.attempt.hex,
            stage.value,
            reason.value,
            upstream_status,
        )
        raise ServiceUnavailableException(
            message="Worker preparation unavailable"
        ) from None
