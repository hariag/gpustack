"""Stateless public documentation searches via approved MCP endpoints only.

Resolve once per search, check every answer and pin it for the entire exchange.
No caller-supplied URL, method, headers, credentials or callback endpoints.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
from contextlib import AsyncExitStack, suppress
from types import MappingProxyType
from typing import AsyncIterator, NamedTuple

import aiohttp
from yarl import URL

from tokenflash.utils.url_security import (
    URLSecurityError,
    async_resolve_host_addresses,
)

_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
_STATELESS = "2026-07-28"
_CLIENT = {"name": "TokenFlash", "version": "1.0"}
_ADDRESS_POLICY = dict(block_private=True, block_loopback=True, block_reserved=True)
_TIMEOUT = 11
_MAX_BYTES = 2 * 1024 * 1024
_MAX_PAGES = 8


class _Target(NamedTuple):
    endpoint: str
    tool: str
    parameter: str


# The editable display catalog and provider responses never choose destinations.
SEARCH_TARGETS = MappingProxyType(
    {
        "microsoft-learn": _Target(
            "https://learn.microsoft.com/api/mcp", "microsoft_docs_search", "query"
        ),
        "aws-knowledge": _Target(
            "https://knowledge-mcp.global.api.aws",
            "aws___search_documentation",
            "search_phrase",
        ),
        "openai-docs": _Target(
            "https://developers.openai.com/mcp", "search_openai_docs", "query"
        ),
    }
)


class McpError(Exception):
    """Stable machine code and safe public description. Never include peer text."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(code, message)

    def __str__(self):
        return self.args[1]


def _protocol_error() -> McpError:
    return McpError("protocol_error", "服务未返回符合 MCP 协议的响应。")


def _public_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not (ip.is_multicast or getattr(ip, "is_site_local", False))


class _PinnedResolver(aiohttp.abc.AbstractResolver):
    """Return approved IPs while preserving the hostname for TLS verification."""

    def __init__(self, host: str, addresses: tuple[str, ...]):
        self.host = host
        self.addresses = addresses

    async def resolve(
        self, host: str, port: int = 0, family: int = socket.AF_UNSPEC
    ) -> list[dict]:
        if self.host != host:
            raise OSError("Unexpected MCP destination")
        return [
            {
                "hostname": host,
                "host": ip,
                "port": port,
                "family": socket.AF_INET6 if ":" in ip else socket.AF_INET,
                "proto": socket.IPPROTO_TCP,
                "flags": socket.AI_NUMERICHOST,
            }
            for ip in self.addresses
        ]

    async def close(self) -> None:
        pass


async def _connect(host: str) -> aiohttp.TCPConnector:
    try:
        addresses = await async_resolve_host_addresses(host, **_ADDRESS_POLICY)
        if not addresses or not all(_public_ip(ip) for ip in addresses):
            raise URLSecurityError()
    except ValueError:
        raise McpError(
            "unsafe_endpoint", "服务地址无法解析或指向非公网网络。"
        ) from None
    return aiohttp.TCPConnector(
        resolver=_PinnedResolver(host, addresses), use_dns_cache=False, limit=2
    )


def _encode(message: dict) -> bytes:
    try:
        data = json.dumps(message, ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, TypeError, RecursionError):
        raise McpError("invalid_arguments", "工具参数必须是有效的 JSON。") from None
    if len(data) > 128 * 1024:
        raise McpError("too_large", "MCP 请求体超过 128 KiB。")
    return data


def _decode(data: bytes) -> dict:
    try:
        obj = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise _protocol_error() from None
    if not isinstance(obj, dict) or obj.get("jsonrpc") != "2.0":
        raise _protocol_error()
    return obj


def _check_status(response: aiohttp.ClientResponse) -> None:
    if 300 <= response.status < 400:
        raise McpError("redirect_blocked", "MCP 地址返回了重定向，请使用最终地址。")
    if response.status in (401, 403):
        raise McpError("auth_required", "服务拒绝访问，请检查凭据和权限。")
    if response.status == 429:
        raise McpError("rate_limited", "上游服务限流，请稍后再试。")
    if not 200 <= response.status < 300:
        raise McpError("http_error", f"MCP 服务返回 HTTP {response.status}。")
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise _protocol_error()


class _Budget:
    """Share limits across the entire conversation, including heartbeats."""

    def __init__(self):
        self.remaining = _MAX_BYTES

    async def chunks(self, response: aiohttp.ClientResponse) -> AsyncIterator[bytes]:
        async for chunk in response.content.iter_chunked(16384):
            self.remaining -= len(chunk)
            if self.remaining < 0:
                raise McpError("too_large", "MCP 返回数据超过安全限制。")
            yield chunk


async def _lines(chunks: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """Split SSE lines before decoding so a UTF-8 character can span chunks."""
    pending = bytearray()
    cr = False
    async for chunk in chunks:
        if cr and chunk.startswith(b"\n"):
            chunk = chunk[1:]
        cr = chunk.endswith(b"\r")
        *lines, last = re.split(rb"\r\n?|\n", chunk)
        for line in lines:
            pending.extend(line)
            yield bytes(pending)
            pending.clear()
        pending.extend(last)


async def _events(
    response: aiohttp.ClientResponse, budget: _Budget
) -> AsyncIterator[tuple[bytes, bytes]]:
    event = b"message"
    data = bytearray()
    async for line in _lines(budget.chunks(response)):
        if not line:
            if data.strip():
                yield event, bytes(data)
            event = b"message"
            data.clear()
            continue
        field, _, value = line.partition(b":")
        if field == b"event":
            event = value.strip()
        elif field == b"data":
            data.extend(value.removeprefix(b" "))
            data.extend(b"\n")


async def _stream_reply(events: AsyncIterator, request_id: int) -> dict:
    async for event, data in events:
        if event not in (b"message", b""):
            continue
        reply = _decode(data)
        if "method" not in reply and reply.get("id") == request_id:
            return reply
    raise _protocol_error()


def _result(reply: dict, request_id: int) -> dict:
    if type(reply.get("id")) is not int or reply["id"] != request_id:
        raise _protocol_error()
    if "method" in reply:
        raise _protocol_error()
    if "error" in reply:
        error = reply["error"]
        if isinstance(error, dict) and error.get("code") == -32601:
            raise McpError("method_not_found", "服务不支持请求的 MCP 方法。")
        raise McpError("rpc_error", "上游服务拒绝了 MCP 请求，请检查参数和权限。")
    result = reply.get("result")
    if (
        not isinstance(result, dict)
        or result.get("resultType", "complete") != "complete"
    ):
        raise _protocol_error()
    return result


class _Connection:
    def __init__(self, client: aiohttp.ClientSession, endpoint: URL):
        self.client = client
        self.endpoint = endpoint
        self.version = None
        self.session_id = None
        self.serial = 0
        self.budget = _Budget()

    def _post(self, method: str, params: dict, notify: bool) -> tuple[dict, bytes]:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.version == _STATELESS:
            headers["Mcp-Method"] = method
            if method == "tools/call":
                headers["Mcp-Name"] = params["name"]
            params = dict(
                params,
                _meta={
                    "io.modelcontextprotocol/protocolVersion": self.version,
                    "io.modelcontextprotocol/clientInfo": _CLIENT,
                    "io.modelcontextprotocol/clientCapabilities": {},
                },
            )
        packet = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            self.serial += 1
            packet["id"] = self.serial
        return headers, _encode(packet)

    async def rpc(self, method: str, params: dict, notify: bool = False) -> dict:
        headers, body = self._post(method, params, notify)
        async with self.client.post(
            self.endpoint, headers=headers, data=body, allow_redirects=False
        ) as response:
            if method == "initialize" and response.status in (400, 404):
                raise McpError("handshake_rejected", "服务不接受初始化握手。")
            _check_status(response)
            if notify:
                return {}
            reply = await self._read(response)
            if method == "initialize":
                self.session_id = response.headers.get("Mcp-Session-Id")
                if self.session_id is not None and not re.fullmatch(
                    "[!-~]{1,512}", self.session_id
                ):
                    self.session_id = None
                    raise _protocol_error()
            return _result(reply, self.serial)

    async def _read(self, response: aiohttp.ClientResponse) -> dict:
        if response.content_type == "text/event-stream":
            return await _stream_reply(_events(response, self.budget), self.serial)
        if response.content_type != "application/json":
            raise _protocol_error()
        data = bytearray()
        async for chunk in self.budget.chunks(response):
            data.extend(chunk)
        return _decode(bytes(data))

    async def initialize(self) -> None:
        try:
            server = await self.rpc(
                "initialize",
                {
                    "protocolVersion": _VERSIONS[0],
                    "capabilities": {},
                    "clientInfo": _CLIENT,
                },
            )
        except McpError as exc:
            # Only probe version compatibility on the handshake. A tool call
            # may have side effects and must never be reissued automatically.
            if exc.code not in {"handshake_rejected", "method_not_found"}:
                raise
            self.session_id = None
            self.version = _STATELESS
            server = await self.rpc("server/discover", {})
            versions = server.get("supportedVersions")
            if not isinstance(versions, list) or _STATELESS not in versions:
                raise McpError("unsupported_version", "服务不支持兼容的 MCP 版本。")
        else:
            version = server.get("protocolVersion")
            if version not in _VERSIONS:
                raise McpError("unsupported_version", "服务不支持兼容的 MCP 版本。")
            self.version = version
            await self.rpc("notifications/initialized", {}, notify=True)
        capabilities = server.get("capabilities")
        if not isinstance(capabilities, dict) or "tools" not in capabilities:
            raise McpError("tools_unsupported", "服务未声明 MCP 工具能力。")

    async def terminate(self) -> None:
        if not self.session_id or not self.version:
            return
        headers = {
            "MCP-Protocol-Version": self.version,
            "Mcp-Session-Id": self.session_id,
        }
        with suppress(aiohttp.ClientError, OSError, TimeoutError):
            async with asyncio.timeout(1):
                async with self.client.delete(
                    self.endpoint, allow_redirects=False, headers=headers
                ):
                    pass

    async def verify(self, target: _Target) -> None:
        """A removed, renamed or incompatible tool requires a new review."""
        seen = set()
        params = {}
        for _ in range(_MAX_PAGES):
            page = await self.rpc("tools/list", params)
            batch = page.get("tools")
            if not isinstance(batch, list):
                raise _protocol_error()
            for item in batch:
                if not isinstance(item, dict) or item.get("name") != target.tool:
                    continue
                schema = item.get("inputSchema")
                if not isinstance(schema, dict) or schema.get("type") != "object":
                    raise _protocol_error()
                properties = schema.get("properties")
                required = schema.get("required", [])
                if (
                    not isinstance(properties, dict)
                    or not isinstance(properties.get(target.parameter), dict)
                    or not isinstance(required, list)
                    or any(key != target.parameter for key in required)
                ):
                    raise _protocol_error()
                field = properties[target.parameter]
                annotations = item.get("annotations") or {}
                if (
                    field.get("type") != "string"
                    or "x-mcp-header" in field
                    or not isinstance(annotations, dict)
                    or annotations.get("destructiveHint") is True
                    or annotations.get("readOnlyHint") is False
                ):
                    raise _protocol_error()
                return
            cursor = page.get("nextCursor")
            if cursor is None:
                raise McpError("tool_unavailable", "已审核的检索工具不可用。")
            if (
                not isinstance(cursor, str)
                or not 0 < len(cursor) <= 4096
                or cursor in seen
            ):
                raise _protocol_error()
            seen.add(cursor)
            params = {"cursor": cursor}
        raise McpError("too_large", "工具分页数量超过限制。")


async def search_documents(slug: str, query: str) -> dict:
    """One approved read operation. Do not replay calls after network failures."""
    if not isinstance(slug, str) or slug not in SEARCH_TARGETS:
        raise McpError("invalid_tool", "未开放此检索工具。")
    if not isinstance(query, str) or not query.strip() or len(query) > 256:
        raise McpError("invalid_arguments", "请输入 1 到 256 个字符。")
    target = SEARCH_TARGETS[slug]
    url = URL(target.endpoint)
    params = {"name": target.tool, "arguments": {target.parameter: query}}
    try:
        async with asyncio.timeout(_TIMEOUT), AsyncExitStack() as stack:
            client = await stack.enter_async_context(
                aiohttp.ClientSession(
                    connector=await _connect(url.raw_host),
                    headers={"Accept-Encoding": "identity"},
                    timeout=aiohttp.ClientTimeout(total=None, connect=5, sock_read=9),
                    cookie_jar=aiohttp.DummyCookieJar(),
                    trust_env=False,
                    auto_decompress=False,
                )
            )
            connection = _Connection(client, url)
            stack.push_async_callback(connection.terminate)
            await connection.initialize()
            await connection.verify(target)
            return await connection.rpc("tools/call", params)
    except TimeoutError:
        raise McpError("timeout", "连接 MCP 服务超时。") from None
    except (aiohttp.ClientError, OSError):
        raise McpError("network_error", "无法建立安全的 MCP 连接。") from None
    except (ValueError, RecursionError):
        raise _protocol_error() from None
