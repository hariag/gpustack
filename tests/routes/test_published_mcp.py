"""Published read-only MCP clients must never inherit the management API."""

from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from tokenflash.routes import published_mcp as api

pytestmark = pytest.mark.asyncio
_PROFILE = "1" * 32
_PATH = f"/v2/gateway/published/{_PROFILE}/mcp"
_TOKEN = "tfm_" + "A" * 43
_HEADERS = {
    "Authorization": "Bearer " + _TOKEN,
    "Accept": "application/json, text/event-stream",
}
_TOOL = {
    "slug": "microsoft-learn",
    "name": "Microsoft Learn",
    "tool": "microsoft_docs_search",
    "revision": 1,
}
_CALL = {"name": _TOOL["tool"], "arguments": {"query": "Azure AI"}}


@pytest.fixture
def registry(monkeypatch):
    listing = AsyncMock(return_value=[_TOOL])
    call = AsyncMock(return_value="Public result")
    monkeypatch.setattr(api.mcp_registry, "external_tools", listing)
    monkeypatch.setattr(api.mcp_registry, "external_call", call)
    return listing, call


async def _post(
    method="tools/list",
    params=None,
    rpc_id=1,
    *,
    headers=None,
    scheme="https",
    raw=None,
    modern=False,
):
    app = FastAPI()
    app.include_router(api.router, prefix="/v2/gateway/published")
    params = dict(params or {})
    supplied = dict(_HEADERS)
    if modern:
        params["_meta"] = {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientCapabilities": {},
        }
        supplied.update({"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method})
        if method == "tools/call":
            supplied["Mcp-Name"] = params["name"]
    packet = {"jsonrpc": "2.0", "method": method, "params": params}
    if rpc_id is not None:
        packet["id"] = rpc_id
    if raw is not None:
        supplied["Content-Type"] = "application/json"
    if isinstance(headers, list):
        supplied = list(supplied.items()) + headers
    else:
        supplied.update(headers or {})
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=f"{scheme}://example.test"
    ) as client:
        if raw is not None:
            return await client.post(_PATH, headers=supplied, content=raw)
        return await client.post(_PATH, headers=supplied, json=packet)


@pytest.mark.parametrize("version", ["2025-03-26", "2025-06-18", "2025-11-25"])
async def test_legacy_initialize_call_and_notifications(registry, version):
    listing, call = registry
    reply = await _post("initialize", {"protocolVersion": version})
    assert reply.json()["result"]["protocolVersion"] == version
    assert reply.json()["result"]["capabilities"] == {"tools": {}}
    headers = {"Mcp-Protocol-Version": version}
    reply = await _post("notifications/initialized", rpc_id=None, headers=headers)
    assert reply.status_code == 202 and not reply.content
    reply = await _post("tools/call", _CALL, "search-1", headers=headers)
    assert reply.json()["result"]["content"][0]["text"] == "Public result"
    assert reply.json()["id"] == "search-1"
    assert listing.await_count == 3
    assert call.await_args.args[:4] == (_PROFILE, _TOKEN, _TOOL["slug"], "Azure AI")


async def test_modern_stateless_and_scoped_list(registry):
    listing, call = registry
    listing.return_value = [
        _TOOL,
        dict(_TOOL, tool="write_document"),
        dict(_TOOL, slug="internal", tool="query_system_logs"),
    ]
    reply = await _post("server/discover", modern=True)
    assert reply.json()["result"]["supportedVersions"] == ["2026-07-28"]
    reply = await _post(modern=True)
    assert reply.headers["Cache-Control"] == "private, no-store"
    result = reply.json()["result"]
    assert result["resultType"] == "complete"
    assert result["ttlMs"] == 0 and result["cacheScope"] == "private"
    assert len(result["tools"]) == 1
    tool = result["tools"][0]
    assert tool["inputSchema"]["additionalProperties"] is False
    assert tool["annotations"]["readOnlyHint"]
    assert tool["name"] == _TOOL["tool"]
    reply = await _post("tools/call", _CALL, modern=True)
    assert not reply.json()["result"]["isError"]
    call.assert_awaited_once()


@pytest.mark.parametrize(
    "headers,scheme,expected",
    [
        ({"X-Forwarded-Proto": "https"}, "http", 403),
        ({"Origin": "https://other.example"}, "https", 403),
        ({"Authorization": "Basic test"}, "https", 401),
        ({"Authorization": "Bearer sk-platform"}, "https", 401),
        ({"Cookie": "session=wrong"}, "https", 401),
        ({"X-Organization-Id": "42"}, "https", 401),
        ({"X-Api-Key": "second-key"}, "https", 401),
        ([("Authorization", "Bearer " + _TOKEN)], "https", 401),
        ([("Mcp-Name", "one"), ("Mcp-Name", "two")], "https", 400),
    ],
)
async def test_transport_and_auth_fail_closed(registry, headers, scheme, expected):
    reply = await _post("tools/call", _CALL, headers=headers, scheme=scheme)
    assert reply.status_code == expected
    assert _TOKEN not in reply.text
    for fn in registry:
        fn.assert_not_awaited()


@pytest.mark.parametrize(
    "raw,status",
    [
        (b"{", 400),
        (b"[]", 400),
        (b'{"id":"one","id":2}', 400),
        (b'{"id":NaN}', 400),
        (br'{"id":"\ud800"}', 400),
        pytest.param(b"a" * (32 * 1024 + 1), 413, id="oversized"),
    ],
)
async def test_untrusted_input_sizes_and_types(registry, raw, status):
    assert (await _post(raw=raw)).status_code == status
    registry[1].assert_not_awaited()


@pytest.mark.parametrize(
    "params",
    [
        {"name": "query_system_logs", "arguments": {"query": "x"}},
        dict(_CALL, arguments={"query": "x", "url": "https://example.com"}),
        dict(_CALL, arguments={"query": "x" * 257}),
        dict(_CALL, arguments={"query": False}),
        dict(_CALL, arguments={"query": " "}),
        dict(_CALL, arguments=[]),
        dict(_CALL, token="not-allowed"),
    ],
)
async def test_invalid_tool_or_query_never_executed(registry, params):
    result = await _post("tools/call", params)
    assert result.json()["error"]["code"] == -32602
    registry[1].assert_not_awaited()


async def test_method_headers_protocol_version_and_notification(registry):
    headers = {"MCP-Protocol-Version": "2026-07-28"}
    response = await _post(headers=headers)
    assert response.json()["error"]["code"] == -32602
    response = await _post(headers={"MCP-Protocol-Version": "unknown"})
    assert response.json()["error"]["code"] == -32022
    for header in ("Mcp-Method", "Mcp-Name"):
        response = await _post("tools/call", _CALL, modern=True, headers={header: "x"})
        assert response.json()["error"]["code"] == -32020
    response = await _post("unknown", modern=True)
    assert response.status_code == 404 and response.json()["error"]["code"] == -32601
    assert (await _post("tools/call", _CALL, rpc_id=None)).status_code == 400
    registry[1].assert_not_awaited()


async def test_deduplication_and_no_tool_replay(registry, monkeypatch):
    _, call = registry
    monkeypatch.setattr(api.time, "time", lambda: 120.0)
    await _post("tools/call", _CALL)
    first = call.await_args.args[-1]
    await _post("tools/call", _CALL)
    assert call.await_args.args[-1] == first
    monkeypatch.setattr(api.time, "time", lambda: 180.0)
    await _post("tools/call", _CALL)
    assert call.await_args.args[-1] != first
    headers = {"Idempotency-Key": "request-123"}
    await _post("tools/call", _CALL, headers=headers)
    previous = call.await_args.args[-1]
    call.side_effect = ValueError("duplicate_call")
    response = await _post("tools/call", _CALL, "new-id", headers=headers)
    assert call.await_args.args[-1] == previous
    assert response.json()["result"]["isError"]
    assert call.await_count == 5


async def test_revoked_credentials_and_provider_errors_do_not_leak(registry):
    listing, call = registry
    call.side_effect = ValueError("private: " + _TOKEN)
    response = await _post("tools/call", _CALL)
    assert response.json()["result"]["isError"]
    assert _TOKEN not in response.text
    call.side_effect = PermissionError
    assert (await _post("tools/call", _CALL)).status_code == 401
    listing.side_effect = PermissionError
    assert (await _post("initialize")).status_code == 401


def test_offline_descriptor():
    tool = api._descriptor({"slug": "production-oee", "tool": "tf_production_oee"})
    assert tool["annotations"]["openWorldHint"] is False
    assert "90 95 99" in tool["description"]
    assert (
        tool["inputSchema"]["properties"]["query"]["description"] == tool["description"]
    )
    assert api._descriptor(_TOOL)["annotations"]["openWorldHint"] is True
