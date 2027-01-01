"""TokenFlash published tools. No sessions, browser auth or management keys."""

import asyncio
import hashlib
import json
import re
import time

from fastapi import APIRouter, Request
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, Response

from tokenflash.gateway import mcp_registry
from tokenflash.gateway.service_catalog import PILOTS

router = APIRouter()
_LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
_MODERN = "2026-07-28"
_SERVER = {"name": "TokenFlash", "version": "1.0"}
_CAPABILITIES = {"tools": {}}
_META = "io.modelcontextprotocol/"
_MAX_BODY = 32 * 1024
_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "minLength": 1,
            "maxLength": 256,
            "description": "Public documentation search terms. Do not send secrets.",
        }
    },
    "required": ["query"],
    "additionalProperties": False,
}
_NO_STORE = {"Cache-Control": "private, no-store"}


def _error(status: int, code: int, message: str, rpc_id=None, data=None):
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return JSONResponse(
        {"jsonrpc": "2.0", "id": rpc_id, "error": error},
        status_code=status,
        headers=_NO_STORE,
    )


def _unauthorized():
    return Response(
        status_code=401,
        headers={**_NO_STORE, "WWW-Authenticate": 'Bearer realm="TokenFlash MCP"'},
    )


def _token(request: Request) -> str:
    # No mixed credentials. The registry verifies the digest, expiry, owner,
    # membership and published revisions for this particular client.
    values = request.headers.getlist("authorization")
    if (
        len(values) != 1
        or request.scope.get("query_string")
        or any(
            key in request.headers
            for key in (
                "cookie",
                "x-api-key",
                "proxy-authorization",
                "x-organization-id",
            )
        )
    ):
        raise PermissionError
    match = re.fullmatch(r"(?i:Bearer) (tfm_[A-Za-z0-9_-]{43})", values[0])
    if not match:
        raise PermissionError
    return match[1]


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError
        obj[key] = value
    return obj


async def _read(request: Request):
    body = bytearray()
    async with asyncio.timeout(10):
        async for chunk in request.stream():
            if len(body) + len(chunk) > _MAX_BODY:
                raise OverflowError
            body.extend(chunk)
    packet = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object)
    # Reject lone surrogates and non-finite numbers before using IDs or arguments.
    json.dumps(packet, ensure_ascii=False, allow_nan=False).encode()
    return packet


def _call_id(
    key: str | None, profile_id: str, token: str, rpc_id, name: str, query: str
) -> str:
    # The registry scopes each unique key to actor, tenant and client. Explicit
    # keys cannot be reused for altered calls. IDs alone collide across clients'
    # short-lived connections, so limit implicit deduplication to a time bucket.
    if key is not None:
        return hashlib.sha256(key.encode()).hexdigest()
    values = [int(time.time()) // 60, profile_id, token, rpc_id, name, query]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def _check_protocol(headers, method, params, rpc_id):
    version = headers.get("mcp-protocol-version")
    if version is not None and version not in (*_LEGACY, _MODERN):
        return _error(
            400,
            -32022,
            "Unsupported protocol version",
            rpc_id,
            {"supported": [_MODERN, *_LEGACY], "requested": version[:32]},
        )
    meta = params.get("_meta", {})
    if not isinstance(meta, dict):
        return _error(400, -32602, "Invalid params", rpc_id)
    if version == _MODERN:
        if _META + "protocolVersion" not in meta or not isinstance(
            meta.get(_META + "clientCapabilities"), dict
        ):
            return _error(400, -32602, "Missing protocol metadata", rpc_id)
        if (
            meta[_META + "protocolVersion"] != version
            or headers.get("mcp-method") != method
            or (
                method == "tools/call" and headers.get("mcp-name") != params.get("name")
            )
        ):
            return _error(400, -32020, "Header mismatch", rpc_id)
    elif method == "server/discover" or _META + "protocolVersion" in meta:
        return _error(400, -32020, "Header mismatch", rpc_id)
    return None


def _descriptor(item: dict):
    info = PILOTS[item["slug"]]
    if info.get("network") == "offline":
        about = info["description"] + " Example: " + info["example"]
        return {
            "name": item["tool"],
            "description": about,
            "inputSchema": {
                **_SCHEMA,
                "properties": {
                    "query": {**_SCHEMA["properties"]["query"], "description": about}
                },
            },
            "annotations": {
                "readOnlyHint": True,
                "destructiveHint": False,
                "openWorldHint": False,
            },
        }
    return {
        "name": item["tool"],
        "description": f"Search public {item['name']} documentation.",
        "inputSchema": _SCHEMA,
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": True,
        },
    }


async def _call_tool(headers, profile_id, token, published, params, rpc_id):
    name = params.get("name")
    args = params.get("arguments")
    if (
        not isinstance(name, str)
        or name not in published
        or not isinstance(args, dict)
        or args.keys() != {"query"}
        or not isinstance(args["query"], str)
        or not 1 <= len(args["query"]) <= 256
        or not args["query"].strip()
        or params.keys() - {"name", "arguments", "_meta"}
    ):
        return _error(400, -32602, "Invalid tool or arguments", rpc_id)
    key = headers.get("idempotency-key")
    if key is not None and not re.fullmatch(r"[!-~]{1,128}", key):
        return _error(400, -32602, "Invalid idempotency key", rpc_id)
    query = args["query"]
    call_id = _call_id(key, profile_id, token, rpc_id, name, query)
    try:
        text = await mcp_registry.external_call(
            profile_id, token, published[name]["slug"], query, call_id
        )
        is_error = False
    except ValueError as exc:
        is_error = True
        text = (
            "Duplicate call. No new request was sent."
            if str(exc) == "duplicate_call"
            else "Search unavailable or query rejected."
        )
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _validate_packet(packet, headers):
    if not isinstance(packet, dict):
        return _error(400, -32600, "Invalid request")
    rpc_id = packet.get("id")
    method = packet.get("method")
    params = packet.get("params", {})
    if (
        packet.get("jsonrpc") != "2.0"
        or not isinstance(method, str)
        or not method
        or "result" in packet
        or "error" in packet
        or ("id" in packet and type(rpc_id) not in (str, int))
        or (isinstance(rpc_id, str) and len(rpc_id) > 256)
    ):
        return _error(400, -32600, "Invalid request")
    if not isinstance(params, dict):
        return _error(400, -32602, "Invalid params", rpc_id)
    return _check_protocol(headers, method, params, rpc_id)


async def _dispatch(request, profile_id, token, published, packet):
    headers = request.headers
    invalid = _validate_packet(packet, headers)
    if invalid is not None:
        return invalid
    rpc_id = packet.get("id")
    method = packet["method"]
    params = packet.get("params", {})
    if "id" not in packet:
        # In particular, a notification must never trigger a tool operation.
        if not method.startswith("notifications/"):
            return Response(status_code=400, headers=_NO_STORE)
        return Response(status_code=202, headers=_NO_STORE)
    modern = headers.get("mcp-protocol-version") == _MODERN
    result = {}
    if method == "initialize" and not modern:
        version = params.get("protocolVersion")
        if not isinstance(version, str) or not version:
            return _error(400, -32602, "Invalid params", rpc_id)
        result = {
            "protocolVersion": version if version in _LEGACY else _LEGACY[0],
            "capabilities": _CAPABILITIES,
            "serverInfo": _SERVER,
        }
    elif method == "server/discover" and modern:
        result = {"supportedVersions": [_MODERN], "capabilities": _CAPABILITIES}
    elif method == "tools/list":
        if params.get("cursor"):
            return _error(400, -32602, "Invalid cursor", rpc_id)
        result = {"tools": [_descriptor(item) for item in published.values()]}
    elif method == "tools/call":
        result = await _call_tool(headers, profile_id, token, published, params, rpc_id)
        if isinstance(result, Response):
            return result
    elif method != "ping":
        return _error(404 if modern else 200, -32601, "Method not found", rpc_id)
    if modern:
        result.update(resultType="complete", _meta={_META + "serverInfo": _SERVER})
        if method in ("server/discover", "tools/list"):
            result.update(ttlMs=0, cacheScope="private")
    return JSONResponse(
        {"jsonrpc": "2.0", "id": rpc_id, "result": result}, headers=_NO_STORE
    )


@router.api_route(
    "/{profile_id}/mcp", methods=["POST", "GET", "DELETE"], include_in_schema=False
)
async def published_mcp(profile_id: str, request: Request) -> Response:
    # Only the ASGI server's trusted proxy configuration may normalize scheme.
    # This endpoint accepts native clients only; browser origins are not enrolled.
    if request.scope.get("scheme") != "https" or "origin" in request.headers:
        return Response(status_code=403, headers=_NO_STORE)
    if request.method != "POST":
        return Response(status_code=405, headers={**_NO_STORE, "Allow": "POST"})
    headers = request.headers
    if any(
        len(headers.getlist(name)) > 1
        for name in (
            "mcp-method",
            "mcp-name",
            "mcp-protocol-version",
            "content-type",
            "idempotency-key",
        )
    ):
        return _error(400, -32600, "Duplicate header")
    try:
        token = _token(request)
        tools = await mcp_registry.external_tools(profile_id, token)
    except PermissionError:
        return _unauthorized()
    if (
        headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
        or headers.get("content-encoding", "identity").lower() != "identity"
    ):
        return Response(status_code=415, headers=_NO_STORE)
    accept = {
        value.partition(";")[0].strip().lower()
        for line in headers.getlist("accept")
        for value in line.split(",")
    }
    if not accept.intersection({"application/json", "*/*", "application/*"}):
        return Response(status_code=406, headers=_NO_STORE)
    try:
        packet = await _read(request)
    except (ValueError, RecursionError):
        return _error(400, -32700, "Parse error")
    except OverflowError:
        return Response(status_code=413, headers=_NO_STORE)
    except (TimeoutError, ClientDisconnect):
        return Response(status_code=408, headers=_NO_STORE)
    published = {
        item["tool"]: item
        for item in tools
        if item.get("slug") in PILOTS
        and item.get("tool") == PILOTS[item["slug"]]["pilot"]
    }
    try:
        return await _dispatch(request, profile_id, token, published, packet)
    except PermissionError:
        return _unauthorized()
