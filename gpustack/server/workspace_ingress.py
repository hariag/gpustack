"""Dedicated browser workspace service; not part of the default server app."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, replace
from importlib.metadata import entry_points
from math import isfinite
from typing import AsyncContextManager, Callable, Optional, Tuple
from urllib.parse import urlsplit

from fastapi import FastAPI
from sqlmodel.ext.asyncio.session import AsyncSession
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from gpustack.api.workspace_browser_lab_router import (
    LabModel,
    LabSettings,
    _create_workspace_browser_router,
)
from gpustack.api.workspace_sse_capture import BoundWorkerSSE
from gpustack.api.workspace_terminal_receipt import PilotAttempt
from gpustack.config.config import Config
from gpustack.security import JWTManager
from gpustack.server.workspace_submission_recovery import WorkspaceSubmissionReview

PREFIX = "/v2/workspace-playground"
_ROUTES = {
    PREFIX + "/models": "GET",
    PREFIX + "/chat-stream": "POST",
}
_RECOVERY_ROUTES = {
    **_ROUTES,
    PREFIX + "/submissions": "POST",
    PREFIX + "/submission-status": "GET",
}
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_MAX_HEADERS = 32 * 1024
_MAX_HEADER_COUNT = 96
_STARTUP_SECONDS = 12


@dataclass(frozen=True)
class WorkspaceIngressBudgets:
    admission: float = 8
    body: float = 3
    worker_open: float = 5
    worker_idle: float = 8
    stream: float = 30
    write: float = 3

    def validate(self) -> None:
        ceilings = (
            (self.admission, 12),
            (self.body, 5),
            (self.worker_open, 8),
            (self.worker_idle, 15),
            (self.stream, 30),
            (self.write, 5),
        )
        if (
            any(
                type(value) not in (int, float)
                or not 0 < value <= ceiling
                or not isfinite(value)
                for value, ceiling in ceilings
            )
            or self.body > self.admission
            or max(self.worker_open, self.worker_idle, self.write) > self.stream
        ):
            raise ValueError("invalid workspace ingress deadlines")


@dataclass(frozen=True)
class WorkspaceIngressSettings:
    enabled: bool = False
    trusted_origin: Optional[str] = None
    models: Tuple[LabModel, ...] = ()
    budgets: WorkspaceIngressBudgets = WorkspaceIngressBudgets()
    submission_recovery: bool = False


_DEFAULT_SETTINGS = WorkspaceIngressSettings()


@dataclass(frozen=True)
class WorkspaceIngressRuntime:
    server_config: Config
    jwt_manager: JWTManager
    open_session: Callable[[], AsyncContextManager[AsyncSession]]
    stream_transport: Callable[[PilotAttempt, str], AsyncContextManager[BoundWorkerSSE]]
    submission_review: Optional[WorkspaceSubmissionReview] = None


@asynccontextmanager
async def _bounded_transport(transport, attempt, prompt, budgets):
    async with AsyncExitStack() as stack:
        async with asyncio.timeout(budgets.worker_open) as opening:
            bound = await stack.enter_async_context(transport(attempt, prompt))
        if opening.expired():
            raise TimeoutError

        async def chunks():
            # Includes the wait before the first bytes and between reads.
            iterator = aiter(bound.chunks)
            while True:
                async with asyncio.timeout(budgets.worker_idle) as idle:
                    try:
                        chunk = await anext(iterator)
                    except StopAsyncIteration:
                        if idle.expired():
                            raise TimeoutError from None
                        return
                if idle.expired():
                    raise TimeoutError
                yield chunk

        yield replace(bound, chunks=chunks())


class _ExactWorkspaceIngress:
    def __init__(self, app, budgets, routes):
        self.app = app
        self.budgets = budgets
        self.routes = routes

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        if scope["type"] != "http":
            return

        runtime = self.app.state.workspace_runtime
        path = scope["path"]
        if (
            runtime is None
            or scope["scheme"] != "https"
            or scope.get("root_path")
            or self.routes.get(path) != scope["method"]
            or scope.get("raw_path") != path.encode("utf-8")
            or scope.get("query_string", b"")
        ):
            return await self._deny(scope, receive, send, 404)
        headers = scope["headers"]
        if (
            len(headers) > _MAX_HEADER_COUNT
            or sum(len(name) + len(value) + 4 for name, value in headers) > _MAX_HEADERS
        ):
            return await self._deny(scope, receive, send, 431)

        async def bounded_send(message):
            if self.app.state.workspace_runtime is not runtime:
                raise OSError("workspace ingress stopped")
            try:
                async with asyncio.timeout(self.budgets.write):
                    await send(message)
            except TimeoutError as exc:
                # Let the ASGI server close the transport. Do not attempt to
                # send a replacement response or finish an incomplete stream.
                raise OSError("workspace peer write timed out") from exc

        return await self.app(scope, receive, bounded_send)

    async def _deny(self, scope, receive, send, status):
        response = JSONResponse(
            {"error": "Workspace service unavailable"},
            status_code=status,
            headers=_NO_STORE,
        )
        async with asyncio.timeout(self.budgets.write):
            await response(scope, receive, send)


def _validate_runtime(runtime, recovery):
    if (
        not isinstance(runtime, WorkspaceIngressRuntime)
        or not isinstance(runtime.server_config, Config)
        or not isinstance(runtime.jwt_manager, JWTManager)
        or not callable(runtime.open_session)
        or not callable(runtime.stream_transport)
    ):
        raise ValueError("workspace private runtime unavailable")
    if recovery and not (
        isinstance(runtime.submission_review, WorkspaceSubmissionReview)
        and runtime.submission_review.available
    ):
        raise ValueError("workspace submission recovery unavailable")


def _workspace_lifespan(enabled, recovery, open_runtime):
    @asynccontextmanager
    async def lifespan(app):
        if not enabled:
            yield
            return
        # Do not start a separate OSS service that would bypass auth hooks
        # installed on the ordinary or enterprise application.
        if entry_points(group="gpustack.plugins"):
            raise ValueError("workspace ingress does not support extensions")
        async with AsyncExitStack() as stack:
            async with asyncio.timeout(_STARTUP_SECONDS) as deadline:
                runtime = await stack.enter_async_context(open_runtime())
            if deadline.expired():
                raise ValueError("workspace private runtime unavailable")
            _validate_runtime(runtime, recovery)
            app.state.server_config = runtime.server_config
            app.state.jwt_manager = runtime.jwt_manager
            app.state.workspace_runtime = runtime
            try:
                yield
            finally:
                # Withdraw before tearing down resources or awaiting cleanup.
                app.state.workspace_runtime = None
                app.state.jwt_manager = None
                app.state.server_config = None

    return lifespan


def _running_runtime(app):
    runtime = app.state.workspace_runtime
    if runtime is None:
        raise RuntimeError("workspace private runtime stopped")
    return runtime


def create_workspace_ingress(
    settings: WorkspaceIngressSettings = _DEFAULT_SETTINGS,
    *,
    open_runtime: Optional[
        Callable[[], AsyncContextManager[WorkspaceIngressRuntime]]
    ] = None,
) -> ASGIApp:
    """Create the service behind an explicitly selected HTTPS/mTLS route.

    The caller owns its private TLS listener, peer authentication and trusted
    worker connector. Run with lifespan on and proxy header handling off.
    Neither config reload nor changing the app in place is supported.
    """
    budgets = settings.budgets
    budgets.validate()
    enabled = settings.enabled is True
    recovery = settings.submission_recovery is True
    if recovery and not enabled:
        raise ValueError("submission recovery requires enabled workspace ingress")
    if enabled:
        if (
            not settings.trusted_origin
            or urlsplit(settings.trusted_origin).scheme != "https"
        ):
            raise ValueError("workspace ingress requires an exact HTTPS origin")
        if not callable(open_runtime):
            raise ValueError("workspace ingress requires a private runtime")

    app = FastAPI(
        lifespan=_workspace_lifespan(enabled, recovery, open_runtime),
        redirect_slashes=False,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.workspace_runtime = None

    if enabled:

        @asynccontextmanager
        async def session():
            runtime = _running_runtime(app)
            async with runtime.open_session() as opened:
                yield opened

        @asynccontextmanager
        async def stream(attempt, prompt):
            runtime = _running_runtime(app)
            async with _bounded_transport(
                runtime.stream_transport, attempt, prompt, budgets
            ) as bound:
                yield bound

        def submission_review():
            return _running_runtime(app).submission_review

        app.include_router(
            _create_workspace_browser_router(
                prefix=PREFIX,
                settings=LabSettings(
                    enabled=True,
                    trusted_origin=settings.trusted_origin,
                    models=settings.models,
                    streaming_enabled=True,
                ),
                open_session=session,
                stream_transport=stream,
                admission_seconds=budgets.admission,
                body_seconds=budgets.body,
                stream_seconds=budgets.stream,
                open_submission_review=submission_review if recovery else None,
            )
        )

    return _ExactWorkspaceIngress(
        app, budgets, _RECOVERY_ROUTES if recovery else _ROUTES
    )
