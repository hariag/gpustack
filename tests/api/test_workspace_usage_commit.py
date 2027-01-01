from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, Request, Response

from tokenflash.api import middlewares
from tokenflash.api.workspace_usage_commit import note_native_usage_commit


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case, expected_calls",
    [
        ("exact", 0),
        ("absent", 1),
        ("plain", 1),
        ("different_body", 1),
        ("different_operation", 1),
    ],
)
async def test_only_exact_committed_response_skips_legacy_recorder(
    monkeypatch, case, expected_calls
):
    app = FastAPI()
    app.add_middleware(middlewares.ModelUsageMiddleware)
    p = b'{"id":"opaque","usage":{"prompt_tokens":3,"completion_tokens":1}}'
    measured = []

    async def record(request, response_body, *args):
        measured.append(response_body)

    monkeypatch.setattr(middlewares, "_record_non_streaming_usage", record)

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        operation = SimpleNamespace(operation_id=uuid4())
        if case != "plain":
            request.state.native_workspace_route_identity = operation
        if case in ("exact", "different_body", "different_operation"):
            note_native_usage_commit(
                request, operation, 1, p if case != "different_body" else b"other"
            )
        if case == "different_operation":
            request.state.native_workspace_route_identity = SimpleNamespace(
                operation_id=uuid4()
            )
        return Response(p, media_type="application/json")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        response = await c.post("/v1/chat/completions")
    assert response.status_code == 200 and response.content == p
    assert measured == [p] * expected_calls
