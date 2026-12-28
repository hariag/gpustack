"""Optional private Worker control plane; never mounted on Server ingress."""

from hmac import compare_digest

from fastapi import APIRouter, Depends, Request

from gpustack.api.auth import worker_proxy_auth
from gpustack.api.exceptions import NotFoundException, ServiceUnavailableException
from gpustack.worker.workspace_remote_prepare import (
    RemotePrepareUnavailable,
    WorkerWorkspaceRemotePrepare,
    WorkspacePrepareFrame,
)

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
        raise ServiceUnavailableException(
            message="Worker preparation unavailable"
        ) from exc
