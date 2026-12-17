"""Private GPUStack sidecar using the pinned DLRouter data plane.

The caller supplies a deployment-scoped snapshot of worker IPs and ports.
Do not expose this sidecar to end users; GPUStack owns authentication.
"""

import argparse
import asyncio
import ipaddress
import logging
import re
from contextlib import asynccontextmanager, suppress
from contextvars import ContextVar
from urllib.parse import urlsplit

import aiohttp
import httpx
from dlrouter.backends.vllm.backend import VLLMBackend
from dlrouter.backends.vllm.kv_transfer import VLLMKVTransferAdapter
from dlrouter.constants import EngineRole, RoutingStrategy, ServingStrategy
from dlrouter.core.node_manager import NodeManager
from dlrouter.core.proxy_engine import ProxyEngine
from dlrouter.models.node import NodeStatus
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from kv_routing import CanonicalPrompt, PrefillRouting

_canonical_prompt: ContextVar[CanonicalPrompt | None] = ContextVar(
    "deeplink_canonical_prompt", default=None
)


def endpoint(value: str) -> str:
    """Accept only explicit HTTP worker IPs and ports, never discovery URLs."""
    try:
        parsed = urlsplit(value)
        address = ipaddress.ip_address(parsed.hostname or "")
        port = parsed.port
        if (
            parsed.scheme != "http"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
            or "%" in value
            or "?" in value
            or "#" in value
            or address.is_unspecified
            or address.is_multicast
            or port is None
            or port == 0
        ):
            raise ValueError
    except ValueError:
        raise ValueError("Expected an explicit HTTP worker IP and port") from None
    host = f"[{address}]" if address.version == 6 else str(address)
    return f"http://{host}:{port}"


class RequiredTransferAdapter(VLLMKVTransferAdapter):
    """Never dispatch Decode when Prefill failed to hand off its KV blocks."""

    def extract_transfer_context(self, prefill_response_json):
        context = super().extract_transfer_context(prefill_response_json)
        if (
            not context
            or context.get("do_remote_prefill") is not True
            or not context.get("remote_engine_id")
            or not context.get("remote_block_ids")
        ):
            raise ValueError("Missing usable Prefill KV transfer metadata")
        return context


_VLLM_EVENT_END = re.compile(rb"\r?\n\r?\n")
_MAX_VLLM_EVENT_BYTES = 8 * 1024 * 1024


def _vllm_done_event(frame: bytes) -> bool:
    if b"[DONE]" not in frame:
        return False
    data = []
    event = b""
    for line in frame.split(b"\n"):
        field, _, value = line.removesuffix(b"\r").partition(b":")
        value = value.removeprefix(b" ")
        if field == b"data":
            data.append(value)
            if len(data) > 1:
                return False
        elif field == b"event":
            event = value
    return event in (b"", b"message") and data == [b"[DONE]"]


async def _complete_vllm_events(chunks):
    """Forward complete OpenAI SSE frames without treating clean EOF as success."""
    pending = bytearray()
    async for chunk in chunks:
        # A separator is at most four bytes (CRLF + CRLF).
        search_from = max(0, len(pending) - 3)
        pending.extend(chunk)
        consumed = 0
        for boundary in _VLLM_EVENT_END.finditer(pending, search_from):
            if boundary.end() - consumed > _MAX_VLLM_EVENT_BYTES:
                raise RuntimeError("Worker event exceeded the stream limit")
            terminal = _vllm_done_event(bytes(pending[consumed : boundary.start()]))
            yield bytes(pending[consumed : boundary.end()])
            if terminal:
                return
            consumed = boundary.end()
        del pending[:consumed]
        if len(pending) > _MAX_VLLM_EVENT_BYTES:
            raise RuntimeError("Worker event exceeded the stream limit")
    # Never flush a partial frame: a synthesized error separator must not
    # accidentally turn an unfinished worker [DONE] into a success event.
    raise RuntimeError("Worker stream ended before its terminal event")


class ManagedVLLMBackend(VLLMBackend):
    def _build_two_stage_executor(self):
        executor = super()._build_two_stage_executor()
        executor.adapter = RequiredTransferAdapter()
        return executor

    async def _send(self, node_url, endpoint, data, request_id=None):
        session = await self._get_session()
        headers = {"X-Request-Id": request_id} if request_id else None
        response = await session.post(
            node_url + endpoint, json=data, headers=headers, allow_redirects=False
        )
        if not 200 <= response.status < 300:
            response.release()
            raise RuntimeError("Worker rejected inference")
        return response

    async def forward_with_request_id(
        self, node_url, endpoint, request_data, request_id
    ):
        async with await self._send(
            node_url, endpoint, request_data, request_id
        ) as response:
            return await response.text()

    async def stream_forward_with_request_id(
        self, node_url, endpoint, request_data, request_id
    ):
        try:
            async with await self._send(
                node_url, endpoint, request_data, request_id
            ) as response:
                if response.content_type != "text/event-stream":
                    raise RuntimeError("Worker did not return an event stream")
                async for frame in _complete_vllm_events(response.content.iter_any()):
                    yield frame
        except (aiohttp.ClientError, TimeoutError, RuntimeError):
            # Downstream headers have already been sent. Signal failure using
            # an SSE error, never a fake completion or injected success marker.
            yield b'\n\ndata: {"error":{"message":"Inference stream interrupted"}}\n\n'

    async def forward_request(self, node_url, endpoint, request_data, stream=False):
        return await self.forward_with_request_id(
            node_url, endpoint, request_data, None
        )

    async def stream_forward(self, node_url, endpoint, request_data):
        async for chunk in self.stream_forward_with_request_id(
            node_url, endpoint, request_data, None
        ):
            yield chunk


class RoleBalancedNodeManager(NodeManager):
    """One independent round-robin cursor per role, per isolated deployment."""

    def __init__(
        self,
        backend,
        split: bool,
        prefill_routing: PrefillRouting | None = None,
        route_observer=None,
    ):
        super().__init__(
            backend=backend,
            routing_strategy=RoutingStrategy.ROUND_ROBIN,
            serving_strategy=(
                ServingStrategy.DISTSERVE if split else ServingStrategy.HYBRID
            ),
            cache_status=False,
        )
        self._cursors = dict.fromkeys(EngineRole, 0)
        self._prefill_routing = prefill_routing
        self._route_observer = route_observer

    def get_node_url(self, model_name, role=EngineRole.HYBRID, request_key=None):
        with self._lock:
            nodes = sorted(
                key
                for key, state in self.nodes.items()
                if state.role == role and model_name in state.models
            )
            if not nodes:
                return None
            if role == EngineRole.PREFILL and self._prefill_routing is not None:
                canonical = _canonical_prompt.get()
                if canonical is not None:
                    preferred = self._prefill_routing.choose(canonical, nodes)
                    if preferred is not None:
                        if self._route_observer is not None:
                            self._route_observer(role, preferred, True)
                        return preferred
            index = self._cursors[role] % len(nodes)
            self._cursors[role] = index + 1
            if self._route_observer is not None:
                self._route_observer(role, nodes[index], False)
            return nodes[index]


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse(
        {"error": {"message": message, "type": "deeplink_router_error"}},
        status_code=status,
    )


def _validated_peers(model, hybrid, prefill, decode, prefill_routing):
    if not isinstance(model, str) or not model.strip():
        raise ValueError("A served model name is required")
    if not (
        (hybrid and not (prefill or decode)) or (prefill and decode and not hybrid)
    ):
        raise ValueError("Specify only hybrid workers, or both Prefill and Decode")
    peers = {}
    for role, urls in (
        (EngineRole.HYBRID, hybrid),
        (EngineRole.PREFILL, prefill),
        (EngineRole.DECODE, decode),
    ):
        for url in urls:
            target = endpoint(url)
            if target in peers:
                raise ValueError("Workers must have distinct endpoints")
            peers[target] = role

    if prefill_routing is not None and (
        not prefill
        or not prefill_routing.worker_urls
        or not prefill_routing.worker_urls
        <= {url for url, role in peers.items() if role == EngineRole.PREFILL}
    ):
        raise ValueError("KV residency feeds must belong to this Prefill group")
    return peers


def _worker_lifespan(backend, manager, model, peers, prefill_routing):
    async def probe(client, target, role):
        try:
            reply = await client.get(f"{target}/v1/models")
            reply.raise_for_status()
            models = reply.json()["data"]
            available = isinstance(models, list) and any(
                isinstance(item, dict) and item.get("id") == model for item in models
            )
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            available = False
        if not available:
            manager.remove(target)
            if role == EngineRole.PREFILL and prefill_routing is not None:
                prefill_routing.invalidate(target)
        elif target not in manager.get_nodes(role):
            manager.add(target, NodeStatus(role=role, models=[model]))

    async def refresh(client):
        await asyncio.gather(
            *(probe(client, target, role) for target, role in peers.items())
        )

    async def watch(client):
        while True:
            await asyncio.sleep(2)
            await refresh(client)

    @asynccontextmanager
    async def lifespan(app):
        try:
            async with httpx.AsyncClient(
                timeout=2, follow_redirects=False, trust_env=False
            ) as client:
                await refresh(client)
                task = asyncio.create_task(watch(client))
                try:
                    yield
                finally:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
        finally:
            await backend.close()

    return lifespan


def create_app(
    model,
    *,
    hybrid=(),
    prefill=(),
    decode=(),
    prefill_routing: PrefillRouting | None = None,
    route_observer=None,
):
    peers = _validated_peers(model, hybrid, prefill, decode, prefill_routing)

    # Use the real upstream vLLM two-hop executor; do not turn a P/D failure
    # into a hybrid request. Don't use the upstream mutable admin API or its
    # prompt-prefix logging/validation handlers.
    backend = ManagedVLLMBackend.create()
    manager = RoleBalancedNodeManager(
        backend,
        split=bool(prefill),
        prefill_routing=prefill_routing,
        route_observer=route_observer,
    )
    proxy = ProxyEngine(manager)

    # DLRouter transports can include backend bodies in exceptions. The
    # private sidecar logs only lifecycle/access metadata, not those bodies.
    upstream_log = logging.getLogger("dlrouter")
    upstream_log.handlers[:] = [logging.NullHandler()]
    upstream_log.propagate = False
    lifespan = _worker_lifespan(backend, manager, model, peers, prefill_routing)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    def ready():
        return (
            bool(manager.prefill_nodes and manager.decode_nodes)
            if prefill
            else bool(manager.hybrid_nodes)
        )

    @app.get("/health")
    async def health():
        return {"status": "ready"} if ready() else _error("No ready workers", 503)

    @app.get("/v1/models")
    async def models():
        return {
            "object": "list",
            "data": [{"id": model, "object": "model"}] if ready() else [],
        }

    @app.post("/v1/chat/completions")
    @app.post("/v1/completions")
    async def inference(request: Request):
        try:
            data = await request.json()
        except (ValueError, UnicodeError):
            return _error("Invalid JSON request", 400)
        if not isinstance(data, dict) or not isinstance(
            data.get("stream", False), bool
        ):
            return _error("Invalid inference request", 400)
        if data.get("model") != model:
            return _error("Unknown model", 404)
        if any(key in data for key in ("kv_transfer_params", "request_id")):
            return _error("Transport fields are managed by the router", 400)
        if not ready():
            return _error("No ready workers", 503)
        canonical = None
        if prefill_routing is not None:
            data, canonical = await prefill_routing.prepare(request.url.path, data)
        # Pinned executor selects P/D before awaiting Prefill, and long
        # before returning its optional streaming response. No prompt needs
        # to go in DLRouter's request_key or survive this request task.
        token = _canonical_prompt.set(canonical)
        try:
            return await proxy.dispatch(
                request_data=data,
                model_name=model,
                endpoint=request.url.path,
                stream=data.get("stream", False),
            )
        finally:
            _canonical_prompt.reset(token)

    return app


def main():
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    for role in ("hybrid", "prefill", "decode"):
        parser.add_argument(f"--{role}", action="append", default=[])
    args = parser.parse_args()
    try:
        app = create_app(
            args.model, hybrid=args.hybrid, prefill=args.prefill, decode=args.decode
        )
    except ValueError as exc:
        parser.error(str(exc))
    uvicorn.run(app, host=args.host, port=args.port, access_log=False, workers=1)


if __name__ == "__main__":
    main()
