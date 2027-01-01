"""Direct video transport uses the creator's ledger and the selected engine."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse

from tokenflash.api.exceptions import NotFoundException, ServiceUnavailableException
from tokenflash.routes import video_jobs
from tokenflash.schemas.videos import VideoRequestParams


@pytest.mark.parametrize(
    "identity",
    [(1, None, "2"), (3, "key", "2"), (3, None, "9"), (3, None, None)],
)
def test_job_lookup_requires_creator_key_and_scope(identity):
    job = SimpleNamespace(
        origin_job_id="video-1", user_id=3, access_key=None, organization_id="2"
    )
    video_jobs._check_owner(job, (3, None, "2"))
    with pytest.raises(NotFoundException):
        video_jobs._check_owner(job, identity)


@pytest.mark.asyncio
async def test_created_job_pins_its_replica_and_scope(monkeypatch):
    session = MagicMock()
    session.commit = AsyncMock()
    factory = MagicMock()
    factory.return_value.__aenter__.return_value = session
    monkeypatch.setattr(video_jobs, "async_session", factory)
    response = JSONResponse({"id": "video-123", "status": "queued"})
    proxy = AsyncMock(return_value=response)
    monkeypatch.setattr(video_jobs.openai, "proxy_request_by_model", proxy)
    user = SimpleNamespace(id=5)
    ctx = SimpleNamespace(current_principal_id=3)
    request = SimpleNamespace(
        url=SimpleNamespace(path="/v1/videos"),
        state=SimpleNamespace(
            model=SimpleNamespace(id=14, cluster_id=1),
            model_route_id=12,
            video_instance_id=16,
            video_route_name="wan",
            video_request_params=VideoRequestParams(duration_ms=2000),
        ),
    )
    result = await video_jobs.create_video(request, user, ctx)
    public_id = video_jobs._decode(result.body)["id"]
    assert video_jobs._PUBLIC_ID.fullmatch(public_id)
    job = session.add.call_args.args[0]
    assert job.job_key == "direct:" + public_id
    assert job.model_instance_id == 16
    assert job.requested_duration_ms == 2000
    assert job.organization_id == "3"
    assert job.user_id == 5
    assert job.origin_job_id == "video-123"
    assert job.model_route_id == 12
    session.commit.assert_awaited_once()
    proxy.return_value = JSONResponse({"message": "busy"}, status_code=429)
    assert await video_jobs.create_video(request, user, ctx) is proxy.return_value
    proxy.return_value = JSONResponse({"id": ""})
    with pytest.raises(ServiceUnavailableException):
        await video_jobs.create_video(request, user, ctx)
    session.add.assert_called_once()


def test_async_video_router_registers_all_four_operations():
    routes = {(r.path, m) for r in video_jobs.router.routes for m in r.methods}
    assert routes == {
        ("/videos", "POST"),
        ("/videos/{video_id}", "GET"),
        ("/videos/{video_id}", "DELETE"),
        ("/videos/{video_id}/content", "GET"),
    }
