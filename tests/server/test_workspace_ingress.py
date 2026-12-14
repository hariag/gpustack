"""Private service lifecycle and finite wait contracts, with owned fixtures."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.testclient import TestClient

from gpustack.api import workspace_browser_lab_router as core
from gpustack.api.workspace_sse_capture import BoundWorkerSSE
from gpustack.api.workspace_worker_binding import (
    DedicatedLabBinding,
    DedicatedPilotPolicy,
)
from gpustack.config.config import Config
from gpustack.security import JWTManager
from gpustack.server import workspace_ingress as service
from gpustack.server.workspace_submission_recovery import WorkspaceSubmissionReview
from gpustack.server.workspace_ingress import (
    PREFIX,
    WorkspaceIngressBudgets,
    WorkspaceIngressRuntime,
    WorkspaceIngressSettings,
    _bounded_transport,
    create_workspace_ingress,
)

BASE = "https://workspace.example.invalid"
HEADERS = {
    "Sec-Fetch-Site": "same-origin",
    "Origin": BASE,
    "Cookie": "gpustack_session=a.b.c",
    "X-Organization-Id": "1",
    "Content-Type": "application/json",
}
MODEL = core.LabModel(
    1,
    "sandbox/model",
    "Visible model",
    "sandbox-engine",
    DedicatedPilotPolicy(True, DedicatedLabBinding(2, 3, 4, 5)),
)


@asynccontextmanager
async def _forbidden(*args):
    pytest.fail("must not open this resource")
    yield


def _settings(budget=None):
    return WorkspaceIngressSettings(
        True, BASE, (MODEL,), budget or WorkspaceIngressBudgets()
    )


def test_default_off_during_lifespan_does_not_open_runtime():
    app = create_workspace_ingress(open_runtime=_forbidden)
    with TestClient(app, base_url=BASE, follow_redirects=False) as client:
        for method, path in (
            ("GET", PREFIX + "/models"),
            ("POST", PREFIX + "/chat-stream"),
            ("POST", PREFIX + "/submissions"),
            ("GET", PREFIX + "/submission-status"),
            ("POST", "/v2/workspace-playground-lab/chat-stream"),
            ("POST", "/v1/chat/completions"),
            ("GET", "/openapi.json"),
        ):
            response = client.request(method, path, headers=HEADERS)
            assert response.status_code == 404 and "location" not in response.headers


@pytest.mark.parametrize(
    "settings,open_runtime",
    [
        (WorkspaceIngressSettings(enabled=True), _forbidden),
        (WorkspaceIngressSettings(True, "http://127.0.0.1", (MODEL,)), _forbidden),
        (WorkspaceIngressSettings(True, BASE + "/suffix", (MODEL,)), _forbidden),
        (WorkspaceIngressSettings(True, BASE, (MODEL, MODEL)), _forbidden),
        (_settings(), None),
        (_settings(WorkspaceIngressBudgets(body=6)), _forbidden),
        (_settings(WorkspaceIngressBudgets(admission=1)), _forbidden),
        (_settings(WorkspaceIngressBudgets(worker_idle=float("nan"))), _forbidden),
        (_settings(WorkspaceIngressBudgets(stream=True)), _forbidden),
    ],
)
def test_invalid_enabled_configuration_never_constructs(settings, open_runtime):
    with pytest.raises(ValueError):
        create_workspace_ingress(settings, open_runtime=open_runtime)


def test_runtime_startup_failure_is_not_serving():
    @asynccontextmanager
    async def bad():
        yield object()

    app = create_workspace_ingress(_settings(), open_runtime=bad)
    with pytest.raises(ValueError, match="runtime unavailable"):
        with TestClient(app, base_url=BASE):
            pytest.fail("startup did not fail")


def test_extension_entry_point_blocks_the_separate_oss_service():
    app = create_workspace_ingress(_settings(), open_runtime=_forbidden)
    with patch.object(service, "entry_points", return_value=[object()]):
        with pytest.raises(ValueError, match="does not support extensions"):
            with TestClient(app, base_url=BASE):
                pytest.fail("extension policy was bypassed")


def test_startup_deadline_unwinds_the_runtime_context():
    activity = []

    @asynccontextmanager
    async def stalled():
        try:
            await asyncio.Event().wait()
            yield
        finally:
            activity.append("closed")

    with patch.object(service, "_STARTUP_SECONDS", 0.04):
        with pytest.raises(TimeoutError):
            with TestClient(
                create_workspace_ingress(_settings(), open_runtime=stalled)
            ):
                pytest.fail("stalled startup was reported as ready")
    assert activity == ["closed"]


def test_exact_route_lifetime_and_shutdown_remove_admission():
    events = []
    fixture = WorkspaceIngressRuntime(
        Config.model_construct(),
        JWTManager("isolated-test-signing-only", expires_delta=timedelta(seconds=60)),
        _forbidden,
        _forbidden,
    )

    @asynccontextmanager
    async def runtime():
        events.append("start")
        try:
            yield fixture
        finally:
            assert app.app.state.workspace_runtime is None
            assert app.app.state.jwt_manager is None
            events.append("stop")

    app = create_workspace_ingress(_settings(), open_runtime=runtime)
    url = PREFIX + "/models"
    outer = TestClient(app, base_url=BASE, follow_redirects=False)
    assert outer.get(url).status_code == 404  # no ASGI lifespan
    with TestClient(app, base_url=BASE, follow_redirects=False) as client:
        assert (
            client.get(url, headers={"Sec-Fetch-Site": "same-origin"}).status_code
            == 400
        )
        assert (
            client.get(
                url, headers={"Sec-Fetch-Site": "same-origin", "X-Organization-Id": "1"}
            ).status_code
            == 401
        )  # service was active; no app auth call without a cookie
        for method, path in (
            ("GET", url + "/"),
            ("GET", url + "?unused=1"),
            ("GET", PREFIX + "/%6dodels"),
            ("HEAD", url),
            ("POST", url),
            ("OPTIONS", PREFIX + "/chat-stream"),
            ("POST", PREFIX + "/chat"),
            ("POST", PREFIX + "/submissions"),
            ("GET", PREFIX + "/submission-status"),
            ("POST", "/v2/workspace-playground-lab/chat-stream"),
            ("POST", "/v1/chat/completions"),
        ):
            response = client.request(method, path, headers=HEADERS)
            assert response.status_code == 404 and "location" not in response.headers
        assert client.get("http://workspace.example.invalid" + url).status_code == 404
        assert client.get(url, headers={"X-Fixture": "x" * 32768}).status_code == 431
        assert (
            client.get(
                url, headers={"X-Fixture-" + str(i): "ok" for i in range(97)}
            ).status_code
            == 431
        )
        assert (
            client.get(url, headers={**HEADERS, "Host": "other.invalid"}).status_code
            == 403
        )
    assert outer.get(url).status_code == 404
    assert events == ["start", "stop"]


def test_recovery_cannot_fall_back_to_unjournaled_mode():
    @asynccontextmanager
    async def runtime():
        yield WorkspaceIngressRuntime(
            Config.model_construct(),
            JWTManager(
                "isolated-test-signing-only", expires_delta=timedelta(seconds=60)
            ),
            _forbidden,
            _forbidden,
        )

    with pytest.raises(ValueError, match="requires enabled"):
        create_workspace_ingress(WorkspaceIngressSettings(submission_recovery=True))
    settings = WorkspaceIngressSettings(True, BASE, (MODEL,), submission_recovery=True)
    with pytest.raises(ValueError, match="recovery unavailable"):
        with TestClient(create_workspace_ingress(settings, open_runtime=runtime)):
            pytest.fail("recovery was accidentally enabled without its journal")

    @asynccontextmanager
    async def session():
        yield None

    @asynccontextmanager
    async def old_runtime():
        yield WorkspaceIngressRuntime(
            Config.model_construct(),
            JWTManager(
                "isolated-test-signing-only", expires_delta=timedelta(seconds=60)
            ),
            session,
            _forbidden,
        )

    with patch.object(core, "_fresh_scope", return_value=SimpleNamespace()):
        with TestClient(
            create_workspace_ingress(_settings(), open_runtime=old_runtime),
            base_url=BASE,
        ) as client:
            res = client.post(
                PREFIX + "/chat-stream",
                headers={**HEADERS, core.SUBMISSION_HEADER: "opaque-test-ref"},
                json={"model": MODEL.published_id, "prompt": "test"},
            )
            assert res.status_code == 409 and res.headers["cache-control"] == "no-store"


def test_recovery_exact_https_allowlist_rejects_aliases_and_missing_credentials():
    # This test targets the outer ingress only. Real cookie, catalog, worker
    # and journal are separate acceptance in the two-process fixture.
    with patch.object(WorkspaceSubmissionReview, "available", True):
        review = WorkspaceSubmissionReview(object())
        settings = WorkspaceIngressSettings(
            True, BASE, (MODEL,), submission_recovery=True
        )

        @asynccontextmanager
        async def runtime():
            yield WorkspaceIngressRuntime(
                Config.model_construct(),
                JWTManager(
                    "isolated-test-signing-only", expires_delta=timedelta(seconds=60)
                ),
                _forbidden,
                _forbidden,
                review,
            )

        with TestClient(
            create_workspace_ingress(settings, open_runtime=runtime),
            base_url=BASE,
            follow_redirects=False,
        ) as client:
            for method, path in (
                ("GET", PREFIX + "/submissions"),
                ("POST", PREFIX + "/submission-status"),
                ("POST", PREFIX + "/submissions/"),
                ("POST", PREFIX + "/%73ubmissions"),
                ("GET", PREFIX + "/submission-status?operation=fixture"),
                (
                    "GET",
                    "http://workspace.example.invalid" + PREFIX + "/submission-status",
                ),
            ):
                res = client.request(method, path, headers=HEADERS)
                assert res.status_code == 404 and "location" not in res.headers
                assert res.headers["cache-control"] == "no-store"
            headers = {key: value for key, value in HEADERS.items() if key != "Cookie"}
            for method, path in (
                ("POST", "/submissions"),
                ("GET", "/submission-status"),
                ("POST", "/chat-stream"),
            ):
                res = client.request(method, PREFIX + path, headers=headers)
                assert (
                    res.status_code == 401
                    and res.headers["cache-control"] == "no-store"
                )


def test_body_and_scope_admission_have_separate_deadlines():
    async def run():
        stages = []
        slow_scope = False

        @asynccontextmanager
        async def session():
            stages.append("session")
            try:
                yield object()
            finally:
                stages.append("closed")

        @asynccontextmanager
        async def runtime():
            yield WorkspaceIngressRuntime(
                Config.model_construct(),
                JWTManager(
                    "isolated-test-signing-only", expires_delta=timedelta(seconds=60)
                ),
                session,
                _forbidden,
            )

        async def scope(*args):
            if slow_scope:
                await asyncio.Event().wait()
            return SimpleNamespace(current_principal_id=1)

        async def wait_body():
            yield b'{"model":'
            try:
                await asyncio.Event().wait()
                yield b'"sandbox/model","prompt":"fixture"}'
            finally:
                stages.append("body closed")

        budget = WorkspaceIngressBudgets(admission=0.12, body=0.04)
        app = create_workspace_ingress(_settings(budget), open_runtime=runtime)
        url = PREFIX + "/chat-stream"
        with patch.object(core, "_fresh_scope", scope):
            async with app.app.router.lifespan_context(app.app):
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url=BASE
                ) as client:
                    response = await asyncio.wait_for(
                        client.post(url, headers=HEADERS, content=wait_body()), 1.5
                    )
                    assert response.status_code == 408
                    assert stages == ["session", "closed", "body closed"]
                    slow_scope = True
                    response = await asyncio.wait_for(
                        client.post(
                            url,
                            headers=HEADERS,
                            content=json.dumps(
                                {"model": MODEL.published_id, "prompt": "fixture"}
                            ),
                        ),
                        1.5,
                    )
                    assert response.status_code == 503
                    assert stages[-2:] == ["session", "closed"]
                    assert response.headers["cache-control"] == "no-store"

    asyncio.run(run())


@pytest.mark.parametrize("mode", ("opening", "first", "between", "clean"))
def test_worker_waits_end_and_owned_context_closes(mode):
    async def run():
        stages = []

        async def body():
            if mode != "first":
                yield b"fixture bytes"
            if mode != "clean":
                await asyncio.Event().wait()

        @asynccontextmanager
        async def transport(attempt, prompt):
            assert (attempt, prompt) == ("attempt", "prompt")
            try:
                if mode == "opening":
                    await asyncio.Event().wait()
                yield BoundWorkerSSE(
                    "attempt",
                    "target",
                    200,
                    "text/event-stream",
                    body(),
                    lambda: mode == "clean",
                )
            finally:
                stages.append("closed")

        async def consume():
            budget = WorkspaceIngressBudgets(worker_open=0.04, worker_idle=0.04)
            async with _bounded_transport(
                transport, "attempt", "prompt", budget
            ) as response:
                assert (response.attempt_id, response.target) == ("attempt", "target")
                async for item in response.chunks:
                    stages.append(item)
                assert response.at_clean_eof()

        if mode != "clean":
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(consume(), 1.5)
        else:
            await asyncio.wait_for(consume(), 1.5)
        assert stages == (
            [b"fixture bytes"] if mode in ("clean", "between") else []
        ) + ["closed"]

    asyncio.run(run())
