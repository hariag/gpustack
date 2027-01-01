import asyncio
from functools import partial
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
import logging
from pathlib import Path
from typing import Optional
import aiohttp
from fastapi import FastAPI
from fastapi_cdn_host import patch_docs
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.routing import Route

from fastapi.middleware.cors import CORSMiddleware
from tokenflash.api import exceptions, middlewares
from tokenflash.api.auth import BearerTokenAuthenticator
from tokenflash.config.config import Config
from tokenflash import envs
from tokenflash.logging import log_export_configured
from tokenflash.observability import managed_export
from tokenflash.observability.tempo import tempo_http_client
from tokenflash.observability.tracing import inference_tracing
from tokenflash.observability.request_traces import TempoQueryClient
from tokenflash.routes import ui
from tokenflash.routes.routes import api_router, inference_router
from tokenflash.schemas.config import GatewayModeEnum
from tokenflash.server.assistant_mcp import AssistantMCP
from tokenflash.server.worker_tunnel import start_worker_tunnel_release_watcher
from tokenflash.server.db import async_session
from tokenflash.schemas.workers import Worker
from tokenflash.utils.forwarded import ForwardedHostPortMiddleware
from tokenflash.utils.url_security import create_worker_tcp_connector
from tokenflash.security import JWTManager
from tokenflash.gateway.utils import worker_websocket_connect_callback
from tokenflash.websocket_proxy.message import RegisteredClientInfo
from tokenflash.websocket_proxy.message_server import MessageServerHandler


from tokenflash.extension import (
    Plugin,
    PluginContext,
    iter_plugin_classes,
    plugin_needs_instantiation,
    resolve_version_info,
)

logger = logging.getLogger(__name__)


def create_app(cfg: Config) -> FastAPI:
    native_inference = cfg.gateway_mode == GatewayModeEnum.disabled
    log_access = log_export_configured(cfg)
    assistant_mcp = AssistantMCP(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.server_config = cfg
        connector = aiohttp.TCPConnector(
            limit=envs.TCP_CONNECTOR_LIMIT,
            force_close=True,
        )
        app.state.http_client = aiohttp.ClientSession(
            connector=connector, trust_env=True
        )
        app.state.http_client_no_proxy = aiohttp.ClientSession(connector=connector)
        worker_connector = create_worker_tcp_connector(
            limit=envs.TCP_CONNECTOR_LIMIT,
            force_close=True,
        )
        app.state.worker_http_client = aiohttp.ClientSession(
            connector=worker_connector, trust_env=True
        )
        app.state.worker_http_client_no_proxy = aiohttp.ClientSession(
            connector=worker_connector
        )
        tempo_client = None
        ingest_client = None
        try:
            if cfg.get_trace_query_url():
                try:
                    tempo_client = TempoQueryClient(
                        tempo_http_client(
                            cfg.trace_query_tls_dir
                            or (
                                cfg.get_trace_tls_dir()
                                if cfg.use_builtin_tempo() and not cfg.trace_query_url
                                else None
                            )
                        )
                    )
                except OSError:
                    logger.exception("Unable to load Tempo query client credentials")
                app.state.tempo_query_client = tempo_client
            if cfg.get_trace_ingest_url():
                # Managed ingest must have valid credentials before serving requests.
                ingest_client = tempo_http_client(cfg.get_trace_tls_dir())
                app.state.tempo_ingest_client = ingest_client
            tunnel_release = start_worker_tunnel_release_watcher(
                app.state.message_server_handler
            )
            try:
                async with (
                    managed_export.deployment_exports(cfg),
                    assistant_mcp.run(),
                    inference_tracing(
                        cfg.effective_trace_otlp_endpoint,
                        "server",
                        tls_dir=cfg.get_trace_tls_dir(),
                    ) as tracer,
                ):
                    app.state.inference_tracer = tracer
                    try:
                        yield
                    finally:
                        drain_gateway_metrics = getattr(
                            app.state, "drain_gateway_metrics", None
                        )
                        if drain_gateway_metrics is not None:
                            await drain_gateway_metrics()
            finally:
                # Joined, not just cancelled: unsubscribing from the event
                # bus happens in the watcher's own cleanup, and a subscriber
                # left behind would keep receiving releases for a stopped app.
                tunnel_release.cancel()
                with suppress(asyncio.CancelledError):
                    await tunnel_release
        finally:
            app.state.inference_tracer = None
            if ingest_client is not None:
                await ingest_client.close()
            if tempo_client is not None:
                await tempo_client.close()
            await app.state.http_client.close()
            await app.state.http_client_no_proxy.close()
            await app.state.worker_http_client.close()
            await app.state.worker_http_client_no_proxy.close()

    app = FastAPI(
        title="TokenFlash",
        lifespan=lifespan,
        response_model_exclude_unset=True,
        version=resolve_version_info()[0],
        docs_url=None if (cfg and cfg.disable_openapi_docs) else "/docs",
        redoc_url=None if (cfg and cfg.disable_openapi_docs) else "/redoc",
        openapi_url=None if (cfg and cfg.disable_openapi_docs) else "/openapi.json",
    )
    app.router.routes.append(Route("/mcp", endpoint=assistant_mcp))
    # Before patch_docs: it auto-mounts its own plain StaticFiles at /static
    # unless that path is already taken, and whichever mount lands first wins
    # every request under it. Registering ours first means the docs assets
    # (swagger-ui, redoc — the largest files in there) get served from the
    # build's precompressed .gz like the rest of the UI, instead of shadowing
    # our mount into dead code.
    ui.register(app)
    patch_docs(app, Path(__file__).parents[1] / "ui" / "static")
    app.add_middleware(
        ForwardedHostPortMiddleware, trusted_hosts=cfg.get_trusted_hosts()
    )
    app.add_middleware(middlewares.RequestTimeMiddleware)
    app.add_middleware(middlewares.ModelUsageMiddleware)
    app.add_middleware(middlewares.RefreshTokenMiddleware)
    from tokenflash.api.management_audit import ManagementAuditMiddleware

    # Register IP ACL before ManagementAuditMiddleware so the audit middleware
    # is outermost (Starlette runs last-added first) and records platform-level
    # 403 ip.denied responses.
    if getattr(cfg, "ip_access_control_middleware", True):
        app.add_middleware(_IPAccessControlMiddleware, cfg=cfg)
    app.add_middleware(ManagementAuditMiddleware)
    if cfg.enable_cors:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.allow_origins,
            allow_credentials=cfg.allow_credentials,
            allow_methods=cfg.allow_methods,
            allow_headers=cfg.allow_headers,
            expose_headers=[middlewares.TOKENFLASH_REQUEST_ID_HEADER],
        )
    # Preserve native fork metrics while accepting upstream's always-present
    # response request ID and opt-in request-header rewrite.
    app.add_middleware(
        middlewares.InferenceAccessMiddleware,
        paths={
            route.path for route in inference_router.routes if "POST" in route.methods
        },
        log_access=log_access if native_inference else False,
        gateway_downstream=not native_inference,
        collect_metrics=native_inference and not cfg.disable_metrics,
        rewrite_request_headers=(
            not native_inference
            or bool(cfg.effective_trace_otlp_endpoint or log_access)
        ),
    )
    app.include_router(api_router)
    _load_extension_plugins(app, cfg)
    if not native_inference:
        # Starlette's last-added middleware is outermost. Added after the
        # extension plugins, which may add middleware of their own, so marker
        # trust is decided and the header removed before every other server
        # path.
        app.add_middleware(middlewares.GatewayHopMiddleware, cfg=cfg)
    exceptions.register_handlers(app)

    app.state.jwt_manager = JWTManager(
        cfg.jwt_secret_key,
        expires_delta=timedelta(minutes=cfg.jwt_token_expire_minutes),
    )
    app.state.websocket_authenticator = BearerTokenAuthenticator()

    # The product deployment has no federation peers: nothing ever
    # configures one, and the federation branch admits any
    # caller-supplied x-server-* identity. Keep the production endpoint
    # on worker client connections only.
    app.state.message_server_handler = MessageServerHandler(
        listen_address=cfg.get_proxy_listen_address(cfg.get_advertise_address()),
        listen_port=cfg.api_port,
        proxy_port=cfg.get_proxy_port(),
        authenticator=app.state.websocket_authenticator,
        server_info_getter=lambda websocket: None,
        callback_on_connect=partial(
            worker_websocket_connect_callback,
            proxy_address=cfg.get_proxy_url(),
        ),
        callback_on_disconnect=partial(
            worker_websocket_connect_callback,
            proxy_address=None,
            expected_proxy_address=cfg.get_proxy_url(),
        ),
        registration_guard=worker_is_registered,
    )

    return app


class _IPAccessControlMiddleware(BaseHTTPMiddleware):
    """Enforce platform-level inbound IP allow/deny rules before route dispatch."""

    def __init__(self, app, cfg=None):
        super().__init__(app)
        self._cfg = cfg

    async def dispatch(self, request, call_next):
        if request.url.path in ("/healthz", "/readyz"):
            return await call_next(request)
        from contextlib import suppress
        from tokenflash.api.auth import client_ip_getter
        from tokenflash.security_ip import (
            evaluate_ip_access,
            get_cached_ip_snapshot_sync,
            load_ip_rules_snapshot,
        )

        snapshot = get_cached_ip_snapshot_sync()
        if snapshot is None and self._cfg is not None:
            from tokenflash.server.db import async_session

            with suppress(Exception):
                async with async_session() as session:
                    snapshot = await load_ip_rules_snapshot(session, self._cfg)
        if snapshot is not None and snapshot.has_active_rules:
            decision = evaluate_ip_access(
                client_ip_getter(request),
                snapshot,
                check_platform_only=True,
            )
            if not decision.allowed:
                request.state.management_audit_meta = {
                    "action": "ip.denied",
                    "category": "security",
                    "resource_type": "ip_access_rule",
                    "resource_id": (
                        str(decision.matched_rule_id)
                        if decision.matched_rule_id is not None
                        else None
                    ),
                }
                return JSONResponse(
                    status_code=403,
                    content={
                        "message": f"Access denied by IP policy ({decision.reason})"
                    },
                )
        return await call_next(request)


async def worker_is_registered(client: Optional[RegisteredClientInfo]) -> bool:
    """Whether the worker behind a tunnel connection still exists.

    The guard for ``MessageServerHandler``. A deleted worker's process may
    keep running and reconnect its tunnel; with its row gone (or soft
    deleted) the registration is refused, so it cannot take back the address
    a replacement worker needs.
    """
    if client is None:
        return False
    async with async_session() as session:
        # worker_uuid is not unique: a soft-deleted row can share it with the
        # worker that registered again. Any live row is enough.
        workers = await Worker.all_by_field(
            session=session, field="worker_uuid", value=str(client.client_id)
        )
    return any(worker.deleted_at is None for worker in workers)


def load_authentication_plugins(app: FastAPI, cfg: Config) -> None:
    """Install policy state and middleware before registering receiver routes."""
    routes = list(app.routes)
    lifespan = app.router.lifespan_context
    _load_extension_plugins(app, cfg, auth_only=True)
    app.router.routes[:] = routes
    app.router.lifespan_context = lifespan
    app.add_middleware(middlewares.GatewayHopMiddleware, cfg=cfg)


def _load_extension_plugins(app: FastAPI, cfg: Config, *, auth_only: bool = False):
    """Load extension plugins registered via entry points.

    Every registered plugin gets a :class:`PluginContext` on
    ``app.state.plugin_contexts`` regardless of shape — the server
    reuses the contexts at startup for coordinator discovery and task
    collection.

    Two shapes are supported:

    * *static* (preferred): the entry point resolves to a
      ``Plugin`` subclass that does **not** override ``__init__``. It
      is never constructed; core calls its classmethod hooks with its
      context — ``migrate`` then ``setup`` here, the rest at server
      startup.
    * *instance* (legacy): the subclass overrides
      ``__init__(app, cfg)`` and does all of its wiring from the
      constructor. It is appended to ``app.state.extension_plugins``
      exactly as before and no classmethod hook is collected for it.

    With auth_only, only static authentication policies are set up. Database
    migrations remain the API's responsibility. Setup errors refuse startup.
    """
    app.state.extension_plugins = []
    app.state.plugin_contexts = {}
    for name, plugin_class in iter_plugin_classes():
        try:
            if not (
                isinstance(plugin_class, type) and issubclass(plugin_class, Plugin)
            ):
                logger.warning(
                    f"Extension plugin {name} does not implement the Plugin interface."
                )
                continue

            if auth_only and (
                plugin_needs_instantiation(plugin_class)
                or getattr(plugin_class.on_authenticated, "__func__", None)
                is Plugin.on_authenticated.__func__
            ):
                continue

            # Two installed distributions can register the same
            # entry-point name; letting one overwrite the other would
            # silently drop its hooks — and even its coordinator,
            # falling the process back to LocalCoordinator.
            if name in app.state.plugin_contexts:
                raise RuntimeError(
                    f"Duplicate plugin entry-point name '{name}': another "
                    f"distribution already registered it. Remove one of the "
                    f"conflicting packages."
                )

            ctx = PluginContext(name=name, app=app, cfg=cfg, plugin_cls=plugin_class)
            app.state.plugin_contexts[name] = ctx

            if plugin_needs_instantiation(plugin_class):
                plugin = plugin_class(app, cfg)
                app.state.extension_plugins.append(plugin)
                # Record the instance on its context so the server's
                # dispatch loops stay in entry-point order across both
                # plugin shapes.
                ctx.instance = plugin
                logger.info(f"Loaded extension plugin: {name}")
            else:
                if not auth_only:
                    plugin_class.migrate(ctx)
                plugin_class.setup(ctx)
                logger.info(f"Loaded extension plugin: {name}")
        except Exception as e:
            raise RuntimeError(f"Failed to load extension plugin '{name}': {e}") from e
