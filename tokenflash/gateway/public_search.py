"""Project public documentation search results to inert text."""

import json
import re

from tokenflash.gateway.mcp_transport import McpError, search_documents

_MAX_BYTES = 65536
_UNSAFE = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]"
)


def _plain_text(result: dict) -> str:
    """Never forward embedded resources, binary data, server prompts or metadata."""
    if result.get("isError", False) is not False:
        raise ValueError("upstream_unavailable")
    content = result.get("content")
    if not isinstance(content, list):
        raise ValueError("upstream_unavailable")
    text = "\n\n".join(
        block["text"].strip()
        for block in content
        if isinstance(block, dict)
        and block.get("type") == "text"
        and isinstance(block.get("text"), str)
        and block["text"].strip()
    )
    if not text and isinstance(result.get("structuredContent"), dict):
        text = json.dumps(
            result["structuredContent"], ensure_ascii=False, allow_nan=False
        )
    text = _UNSAFE.sub("", text.replace("\r\n", "\n")).strip()
    if not text:
        raise ValueError("upstream_unavailable")
    if len(text.encode("utf-8")) > _MAX_BYTES:
        raise ValueError("result_limit")
    return text


def _reference_text(text: str) -> str:
    """Summarize structured documentation hits without activating remote links."""
    if not text.startswith("{"):
        return text
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return text
    if not isinstance(value, dict):
        return text
    payload = value.get("content")
    hits = value.get("results")
    if hits is None and isinstance(payload, dict):
        hits = payload.get("result")
    if not isinstance(hits, list):
        return text
    output = []
    for hit in hits[:5]:
        if not isinstance(hit, dict):
            continue
        source = hit.get("contentUrl") or hit.get("url")
        title = hit.get("title")
        body = hit.get("context") or hit.get("content") or hit.get("text")
        if not isinstance(title, str) or not isinstance(body, str):
            continue
        title = " ".join(title.split())[:132]
        body = " ".join(body.split())
        if (
            not isinstance(source, str)
            or len(source) > 384
            or not re.fullmatch(
                r"https://(?:learn\.microsoft\.com|(?:[\w-]+\.)*aws\.amazon\.com|developers\.openai\.com)/[^\s<>]*",
                source,
            )
        ):
            source = ""
        limit = 780 - len(source) - len(title)
        summary = body if len(body) <= limit else body[: limit - 1] + "…"
        output.append(f"[{len(output) + 1}] {title}\n{summary}\n{source}".strip())
    if not output:
        return text
    final = _UNSAFE.sub("", "\n\n".join(output))
    if not final:
        raise ValueError("upstream_unavailable")
    return final


async def search(slug: str, query: str) -> str:
    """Called after the registry authorizes the actor and applies input policies."""
    if (
        not isinstance(query, str)
        or not 1 <= len(query) <= 256
        or not query.strip()
        or _UNSAFE.search(query)
    ):
        raise ValueError("invalid_query")
    try:
        result = await search_documents(slug, query.strip())
    except McpError as exc:
        if exc.code == "timeout":
            raise TimeoutError from None
        raise ValueError("upstream_unavailable") from None
    return _reference_text(_plain_text(result))
