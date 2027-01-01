import pytest

from tokenflash.gateway import public_search
from tokenflash.gateway.mcp_transport import McpError

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("query", ["", "\x00", " ", "abc\u202e", None, "词" * 257])
async def test_query_validation_before_network(monkeypatch, query):
    async def forbidden(*args):
        pytest.fail("unexpected request")

    monkeypatch.setattr(public_search, "search_documents", forbidden)
    with pytest.raises(ValueError, match="invalid_query"):
        await public_search.search("microsoft-learn", query)


async def test_project_inert_text_only(monkeypatch):
    async def fake_search(slug, query):
        assert (slug, query) == ("microsoft-learn", "Azure AI")
        return {
            "content": [
                {"type": "image", "data": "unsafe"},
                {"type": "text", "text": "Hello\r\nWorld\u202e"},
                {"type": "resource", "text": "unsafe"},
                {"type": "text", "text": "123"},
            ],
            "_meta": {"secret": "unsafe"},
        }

    monkeypatch.setattr(public_search, "search_documents", fake_search)
    result = await public_search.search("microsoft-learn", " Azure AI ")
    assert result == "Hello\nWorld\n\n123"


@pytest.mark.parametrize(
    "response,reason",
    [
        ({"content": []}, "upstream_unavailable"),
        ({"content": [{"type": "text", "text": "汉" * 22000}]}, "result_limit"),
        (
            {"isError": True, "content": [{"type": "text", "text": "unsafe"}]},
            "upstream_unavailable",
        ),
        (McpError("network_error", "unsafe"), "upstream_unavailable"),
    ],
)
async def test_fails_without_exposing_provider_errors(monkeypatch, response, reason):
    async def fake_search(*args):
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(public_search, "search_documents", fake_search)
    with pytest.raises(ValueError, match=reason):
        await public_search.search("openai-docs", "Responses API")


async def test_render_structured_public_hits_as_readable_bounded_references(
    monkeypatch,
):
    import json

    hits = [
        {
            "title": "Model docs",
            "context": "long example " * 130,
            "url": "https://docs.aws.amazon.com/guide",
        }
    ] * 7

    async def fake(*args):
        return {
            "content": [
                {"type": "text", "text": json.dumps({"content": {"result": hits}})}
            ]
        }

    monkeypatch.setattr(public_search, "search_documents", fake)
    body = await public_search.search("aws-knowledge", "Reference")
    assert body.startswith("[1] Model docs")
    assert body.count("https://docs.aws.amazon.com/guide") == 5
    assert len(body) < 4000
