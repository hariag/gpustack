"""Exercise the public MCP client with fake DNS and in-memory HTTP responses."""

import asyncio
import json
from contextlib import asynccontextmanager

import pytest

from tokenflash.gateway import mcp_transport as mcp

SLUG = "microsoft-learn"
TARGET = mcp.SEARCH_TARGETS[SLUG]
TOOL = {
    "name": TARGET.tool,
    "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
}
RESULT = {"content": [{"type": "text", "text": "工具说明"}]}
QUERY = "Azure AI"
TOKEN = "do-not-expose"
INITIALIZED = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}}


def _rpc(result, request_id=1):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _event(data, event="message"):
    data = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\r\ndata: {data}\r\n\r\n".encode()


class _Response:
    def __init__(self, data=b"", status=200, headers=None, sse=False):
        self.content_type = "text/event-stream" if sse else "application/json"
        self.status = status
        self.headers = headers or {}
        self.content = self
        self.data = data if isinstance(data, bytes) else json.dumps(data).encode()

    async def iter_chunked(self, size):
        # Split UTF-8, CRLF, field names and JSON tokens across chunk boundaries.
        width = 1 if len(self.data) < 2048 else size
        for pos in range(0, len(self.data), width):
            yield self.data[pos : pos + width]


class _Client:
    def __init__(self):
        self.responses = []
        self.requests = []
        self.options = None

    def configure(self, **kwargs):
        self.options = kwargs
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.options["connector"].close()

    @asynccontextmanager
    async def _request(self, method, url, *, headers, allow_redirects, data=None):
        assert not allow_redirects
        body = json.loads(data) if data else {}
        self.requests.append((method, str(url), headers, body))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        yield response

    def post(self, *args, **kwargs):
        return self._request("POST", *args, **kwargs)

    def delete(self, *args, **kwargs):
        return self._request("DELETE", *args, **kwargs)

    def handshake(self):
        self.responses.extend([_Response(_rpc(INITIALIZED)), _Response(status=202)])


@pytest.fixture
def client(monkeypatch):
    async def fake_dns(*args, **kwargs):
        return ("1.1.1.1",)

    client = _Client()
    monkeypatch.setattr(mcp, "async_resolve_host_addresses", fake_dns)
    monkeypatch.setattr(mcp.aiohttp, "ClientSession", client.configure)
    return client


@pytest.mark.asyncio
async def test_validation_pins_the_only_dns_result(monkeypatch):
    calls = []

    async def dns(host, **policy):
        calls.append(host)
        assert all(policy[key] for key in mcp._ADDRESS_POLICY)
        return ("1.1.1.1",) if len(calls) == 1 else ("10.0.0.1",)

    monkeypatch.setattr(mcp, "async_resolve_host_addresses", dns)
    connector = await mcp._connect("example.com")
    try:
        for _ in range(3):
            address = (await connector._resolver.resolve("example.com", 443))[0]
            assert address["host"] == "1.1.1.1"
            assert address["hostname"] == "example.com"
            assert address["port"] == 443
        assert calls == ["example.com"]
        with pytest.raises(OSError):
            await connector._resolver.resolve("another.example", 443)
    finally:
        await connector.close()


@pytest.mark.asyncio
async def test_one_private_dns_answer_rejects_the_entire_request(client, monkeypatch):
    async def dns(*args, **kwargs):
        return ("1.1.1.1", "10.0.0.1")

    monkeypatch.setattr(mcp, "async_resolve_host_addresses", dns)
    with pytest.raises(mcp.McpError) as error:
        await mcp.search_documents(SLUG, QUERY)
    assert error.value.code == "unsafe_endpoint"
    assert not client.requests


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "slug,query",
    [
        ("unknown", QUERY),
        ("https://learn.microsoft.com/api/mcp", QUERY),
        ("microsoft_docs_search", QUERY),
        (None, QUERY),
        (SLUG, ""),
        (SLUG, " " * 10),
        (SLUG, "a" * 257),
        (SLUG, {"query": QUERY, "endpoint": "https://example.com"}),
    ],
)
async def test_only_fixed_documentation_targets(client, slug, query):
    with pytest.raises(mcp.McpError):
        await mcp.search_documents(slug, query)
    assert not client.requests


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "slug,endpoint,name,field",
    [
        (
            "microsoft-learn",
            "https://learn.microsoft.com/api/mcp",
            "microsoft_docs_search",
            "query",
        ),
        (
            "aws-knowledge",
            "https://knowledge-mcp.global.api.aws",
            "aws___search_documentation",
            "search_phrase",
        ),
        (
            "openai-docs",
            "https://developers.openai.com/mcp",
            "search_openai_docs",
            "query",
        ),
    ],
)
async def test_queries_match_reviewed_tools_and_close_sessions(
    client, slug, endpoint, name, field
):
    tool = {
        "name": name,
        "inputSchema": {
            "type": "object",
            "properties": {field: {"type": "string"}},
            "required": [field],
        },
    }
    page = {"tools": [{"name": "other"}], "nextCursor": "next"}
    client.responses = [
        _Response(_rpc(INITIALIZED), headers={"Mcp-Session-Id": "abc"}),
        _Response(status=202),
        _Response(_rpc(page, 2)),
        _Response(_rpc({"tools": [tool]}, 3)),
        _Response(_rpc(RESULT, 4)),
        _Response(status=405),
    ]
    assert await mcp.search_documents(slug, QUERY) == RESULT
    assert not client.options["trust_env"] and not client.options["auto_decompress"]
    assert client.options["headers"] == {"Accept-Encoding": "identity"}
    requests = client.requests
    assert requests[0][3]["method"] == "initialize"
    assert requests[1][3]["method"] == "notifications/initialized"
    assert "id" not in requests[1][3]
    assert requests[2][3]["method"] == "tools/list"
    assert requests[3][3]["params"] == {"cursor": "next"}
    assert requests[4][3]["params"] == {"name": name, "arguments": {field: QUERY}}
    assert requests[-1][0] == "DELETE"
    for _, url, headers, _ in requests[1:]:
        assert url == endpoint
        assert headers["Mcp-Session-Id"] == "abc"
        assert headers["MCP-Protocol-Version"] == "2025-06-18"
        assert "Authorization" not in headers and "Cookie" not in headers


@pytest.mark.asyncio
async def test_sse_post_streams_ignore_heartbeats_and_notifications(client):
    stream = (
        b": ping\r\n\r\n"
        + b"id: first\r\ndata:\r\n\r\n"
        + _event({"jsonrpc": "2.0", "method": "notifications/progress"})
        + _event(_rpc({"ignored": True}, 99))
        + _event(_rpc(RESULT, 3))
    )
    client.responses = [
        _Response(_event(_rpc(INITIALIZED)), sse=True),
        _Response(status=202),
        _Response(_event(_rpc({"tools": [TOOL]}, 2)), sse=True),
        _Response(stream, sse=True),
    ]
    assert await mcp.search_documents(SLUG, QUERY) == RESULT


@pytest.mark.asyncio
async def test_stateless_protocol_discovery_and_headers(client):
    discovery = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}}}
    client.responses = [
        _Response(status=400),
        _Response(_rpc(discovery, 2)),
        _Response(_rpc({"tools": [TOOL]}, 3)),
        _Response(_rpc(RESULT, 4)),
    ]
    assert await mcp.search_documents(SLUG, QUERY) == RESULT
    assert client.requests[1][3]["method"] == "server/discover"
    for _, _, headers, body in client.requests[1:]:
        assert headers["Mcp-Method"] == body["method"]
        assert headers["MCP-Protocol-Version"] == "2026-07-28"
        meta = body["params"]["_meta"]
        assert meta["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"
    assert client.requests[3][2]["Mcp-Name"] == TARGET.tool


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "item",
    [
        {},
        {"name": TARGET.tool},
        dict(TOOL, inputSchema=None),
        dict(TOOL, inputSchema={"type": "object"}),
        dict(TOOL, inputSchema={**TOOL["inputSchema"], "required": ["new"]}),
        dict(TOOL, annotations={"readOnlyHint": False}),
        dict(TOOL, annotations={"destructiveHint": True}),
        dict(TOOL, name="write_document"),
    ],
)
async def test_schema_changes_prevent_tool_execution(client, item):
    client.handshake()
    client.responses.append(_Response(_rpc({"tools": [item]}, 2)))
    with pytest.raises(mcp.McpError):
        await mcp.search_documents(SLUG, QUERY)
    assert len(client.requests) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response,code",
    [
        (_Response(status=307), "redirect_blocked"),
        (_Response(status=403), "auth_required"),
        (_Response(status=429), "rate_limited"),
        (_Response(status=502), "http_error"),
        (_Response(_rpc({}, 9)), "protocol_error"),
        (_Response(b"not JSON"), "protocol_error"),
        (_Response(b"x" * (mcp._MAX_BYTES + 1)), "too_large"),
        (_Response(headers={"Content-Encoding": "gzip"}), "protocol_error"),
        (OSError(TOKEN), "network_error"),
        (asyncio.TimeoutError(TOKEN), "timeout"),
    ],
)
async def test_never_replay_or_echo_tool_failures(client, response, code):
    client.handshake()
    client.responses.append(_Response(_rpc({"tools": [TOOL]}, 2)))
    client.responses.append(response)
    with pytest.raises(mcp.McpError) as error:
        await mcp.search_documents(SLUG, QUERY)
    assert error.value.code == code
    assert TOKEN not in str(error.value)
    assert len(client.requests) == 4


@pytest.mark.asyncio
async def test_cycle_detection(client):
    client.handshake()
    page = {"tools": [], "nextCursor": "again"}
    client.responses.extend([_Response(_rpc(page, n)) for n in (2, 3)])
    with pytest.raises(mcp.McpError) as error:
        await mcp.search_documents(SLUG, QUERY)
    assert error.value.code == "protocol_error"
