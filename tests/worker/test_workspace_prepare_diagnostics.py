"""Isolated diagnostics checks for the private Worker preparation endpoint."""

import asyncio
import json
import logging
from types import SimpleNamespace
from uuid import uuid4

import pytest

from gpustack.api.exceptions import ServiceUnavailableException
from gpustack.utils.model_instance_workers import ModelInstanceEndpoint
from gpustack.worker.workspace_prepare_router import prepare_workspace_worker_call
from gpustack.worker.workspace_proxy_fence import WorkspaceProxyTarget
from gpustack.worker.workspace_remote_prepare import (
    WorkerWorkspaceRemotePrepare,
    WorkspacePrepareFrame,
)

_SENSITIVE = "synthetic-redaction-sentinel"


class Reply:
    def __init__(self, raw, status=200, mime="application/json"):
        self.raw = raw
        self.status = status
        self.content_type = mime
        self.content = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def iter_chunked(self, _n):
        yield self.raw


def setup(mode, maximum):
    expected = WorkspaceProxyTarget(9, 7, 2, 0)
    endpoint = ModelInstanceEndpoint(9, 7, 2, 51234, restart_count=0)
    frame = WorkspacePrepareFrame(
        operation=uuid4(),
        attempt=uuid4(),
        model_id=9,
        instance_id=7,
        worker_id=2,
        restart_count=0,
        messages=[{"role": "user", "content": _SENSITIVE}],
        max_tokens=maximum,
    )
    observed, requested, claims = [], [], []

    class Gate:
        async def observe_candidate_launch(self, *_, **_kw):
            observed.append(True)
            if mode == "launch-io":
                raise OSError(_SENSITIVE)
            if mode == "before":
                return None
            if mode == "after" and len(observed) == 2:
                return ("changed-launch",)
            return ("original-launch",)

        def remember(self, value):
            if mode == "claim-io":
                raise OSError(_SENSITIVE)
            if mode == "claim":
                return False
            claims.append(value)
            return True

    class Engine:
        def post(self, url, **kw):
            template = url.endswith("/apply-template")
            assert template or url.endswith("/tokenize")
            assert kw["allow_redirects"] is False
            requested.append("template" if template else "tokenize")
            if template and mode == "engine-io":
                raise OSError(_SENSITIVE)
            if template and mode == "media":
                return Reply(b"", mime="text/plain")
            if template and mode == "large":
                return Reply(b"x" * (128 * 1024 + 1))
            if template and mode == "render-json":
                return Reply(b"{{synthetic-invalid-json")
            if not template and mode == "token-http":
                return Reply(b"", status=429)
            if not template and mode == "token-shape":
                return Reply(b'{"tokens":[true]}')
            if mode == "payload" and not template:
                return Reply(b'{"tokens":[1]}')
            if template:
                p = "" if mode == "empty-render" else _SENSITIVE
                return Reply(json.dumps({"prompt": p}).encode())
            n = 1000 if mode == "context" else 15
            return Reply(json.dumps({"tokens": [1] * n}).encode())

    if mode == "payload":
        frame.messages[0].content = "\ud800"
    service = WorkerWorkspaceRemotePrepare(
        Gate(),
        target=expected,
        model_alias="synthetic-cpu",
        engine_origin="http://synthetic-redaction-sentinel.invalid",
        enabled=mode != "enrollment",
    )
    state = SimpleNamespace(
        workspace_remote_prepare=service,
        get_instance_endpoint_by_model_instance_id=lambda *_args, **_kwargs: endpoint,
        token="synthetic-redaction-sentinel",
        http_client_no_proxy=Engine(),
    )
    request = SimpleNamespace(
        app=SimpleNamespace(state=state),
        headers={"authorization": "Bearer synthetic-redaction-sentinel"},
    )
    return frame, request, requested, claims


@pytest.mark.parametrize(
    "mode,stage,reason,upstream,calls",
    [
        ("enrollment", "enrollment", "policy", "None", []),
        ("before", "launch_before", "launch", "None", []),
        ("launch-io", "launch_before", "io", "None", []),
        ("engine-io", "template", "io", "None", ["template"]),
        ("media", "template", "media_type", "None", ["template"]),
        ("large", "template", "response_limit", "None", ["template"]),
        ("render-json", "template", "decode", "None", ["template"]),
        ("empty-render", "template", "shape", "None", ["template"]),
        ("token-http", "tokenize", "http", "429", ["template", "tokenize"]),
        ("token-shape", "tokenize", "shape", "None", ["template", "tokenize"]),
        ("context", "context", "context_limit", "None", ["template", "tokenize"]),
        ("after", "launch_after", "launch", "None", ["template", "tokenize"]),
        ("payload", "payload", "decode", "None", ["template", "tokenize"]),
        ("claim", "claim", "rejected", "None", ["template", "tokenize"]),
        ("claim-io", "internal", "io", "None", ["template", "tokenize"]),
    ],
)
def test_prepare_denial_is_generic_and_never_arms_dispatch(
    caplog, mode, stage, reason, upstream, calls
):
    frame, request, observed, claims = setup(mode, 64)
    with (
        caplog.at_level(logging.WARNING),
        pytest.raises(ServiceUnavailableException) as denied,
    ):
        asyncio.run(prepare_workspace_worker_call(frame, request))
    assert denied.value.message == "Worker preparation unavailable"
    assert denied.value.__suppress_context__
    assert observed == calls and not claims
    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.exc_info is None
    assert record.getMessage() == (
        f"workspace_prepare_rejected operation={frame.operation.hex} "
        f"attempt={frame.attempt.hex} stage={stage} reason={reason} upstream_status={upstream}"
    )
    assert _SENSITIVE not in caplog.text


@pytest.mark.parametrize("maximum", [5, 64])
def test_successful_prepare_keeps_bound_output_and_does_not_warn(caplog, maximum):
    frame, request, observed, claims = setup("success", maximum)
    result = asyncio.run(prepare_workspace_worker_call(frame, request))
    assert result["max_tokens"] == maximum
    assert json.loads(result["payload"])["max_tokens"] == maximum
    assert observed == ["template", "tokenize"]
    assert len(claims) == 1
    assert not caplog.records
