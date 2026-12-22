from types import SimpleNamespace
from uuid import uuid4

import pytest

from gpustack.api.exceptions import NotFoundException
from gpustack.utils.model_instance_workers import ModelInstanceEndpoint
from gpustack.worker.workspace_prepare_router import prepare_workspace_worker_call
from gpustack.worker.workspace_remote_prepare import (
    WorkerWorkspaceRemotePrepare,
    WorkspacePrepareFrame,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("actual_worker", [2, 3])
async def test_private_prepare_uses_singleton_resolution_and_checks_worker(
    actual_worker,
):
    served = []

    def standard_singleton(iid, *, model_id, dp_rank=None, worker_id=None):
        assert worker_id is None
        assert iid == 7 and model_id == 9 and dp_rank is None
        return ModelInstanceEndpoint(9, 7, actual_worker, 51234, restart_count=0)

    async def prepare(frame, endpoint, *, client):
        served.append((frame.worker_id, endpoint.worker_id))
        return {"ok": True}

    service = object.__new__(WorkerWorkspaceRemotePrepare)
    service.prepare = prepare
    state = SimpleNamespace(
        workspace_remote_prepare=service,
        get_instance_endpoint_by_model_instance_id=standard_singleton,
        token="unit-placeholder-token",
        http_client_no_proxy=None,
    )
    request = SimpleNamespace(
        app=SimpleNamespace(state=state),
        headers={"authorization": "Bearer unit-placeholder-token"},
    )
    frame = WorkspacePrepareFrame(
        operation=uuid4(),
        attempt=uuid4(),
        model_id=9,
        instance_id=7,
        worker_id=2,
        restart_count=0,
        max_tokens=5,
        messages=[{"role": "user", "content": "Hello"}],
    )
    if actual_worker != 2:
        with pytest.raises(NotFoundException):
            await prepare_workspace_worker_call(frame, request)
        assert not served
    else:
        assert await prepare_workspace_worker_call(frame, request) == {"ok": True}
        assert served == [(2, 2)]


@pytest.mark.parametrize("generation", [None, 0, 3])
def test_standard_legacy_endpoint_carries_only_the_reported_restart(generation):
    from gpustack.schemas.models import ModelInstanceStateEnum
    from gpustack.utils.model_instance_workers import model_instance_endpoints

    instance = SimpleNamespace(
        id=7,
        model_id=9,
        worker_id=2,
        port=51234,
        ports=[51234],
        state=ModelInstanceStateEnum.RUNNING,
        draining_since=None,
        distributed_servers=None,
        restart_count=generation,
    )
    endpoints = model_instance_endpoints(instance)
    assert len(endpoints) == 1
    assert endpoints[0].restart_count == generation
