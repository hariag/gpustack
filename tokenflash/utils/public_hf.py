"""Anonymous, public-only HF mirror requests shared by evaluation and download."""

import asyncio
from contextlib import asynccontextmanager
import json
import re
import socket
from typing import AsyncIterator, Optional
from urllib.parse import parse_qsl, urljoin

import aiohttp
from yarl import URL

from tokenflash.utils.source_revision import PUBLIC_HF_ENDPOINT
from tokenflash.utils.url_security import (
    SafeWorkerResolver,
    validate_http_url,
    validate_resolved_addresses,
)

ENDPOINT = PUBLIC_HF_ENDPOINT
_HOST = re.compile(
    r"hf-mirror\.com|huggingface\.co|cdn-lfs\.huggingface\.co|(?:[a-z0-9-]+\.)*hf\.co"
)
_REPO = re.compile(r"[\w.-]+(?:/[\w.-]+)?", re.ASCII)
_REDIRECTS = (301, 302, 303, 307, 308)


class PublicResolver(SafeWorkerResolver):
    """Require public addresses at connection time, even after a redirect."""

    async def resolve(self, host: str, port: int = 0, family=socket.AF_INET) -> list:
        addresses = await super().resolve(host, port, family)
        validate_resolved_addresses(
            host,
            (entry["host"] for entry in addresses),
            block_private=True,
            block_loopback=True,
            block_reserved=True,
        )
        return addresses


@asynccontextmanager
async def anonymous_session() -> AsyncIterator[aiohttp.ClientSession]:
    """Do not use the SDK's token store, ambient proxies, netrc or cookies."""
    resolver = PublicResolver()
    try:
        async with aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(resolver=resolver, use_dns_cache=False),
            trust_env=False,
            cookie_jar=aiohttp.DummyCookieJar(),
            headers={"Accept-Encoding": "identity"},
            auto_decompress=False,
            timeout=aiohttp.ClientTimeout(total=None, sock_connect=20, sock_read=90),
        ) as client:
            yield client
    finally:
        await resolver.close()


def _checked_url(url: str, previous_host: Optional[str]) -> URL:
    parsed = validate_http_url(
        url, allowed_schemes=("https",), allow_fragment=False, max_length=16384
    )
    if (
        parsed.port not in (None, 443)
        or not _HOST.fullmatch(parsed.hostname)
        or "\\" in url
        or (previous_host is None and parsed.hostname != "hf-mirror.com")
        or (
            parsed.hostname == "hf-mirror.com"
            and previous_host not in (None, "hf-mirror.com")
        )
    ):
        raise ValueError("Unexpected public model download origin")
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        if key.lower() in ("token", "access_token", "authorization", "api_key"):
            raise ValueError("Unexpected credential in a public model request")
        if (
            parsed.hostname == "hf-mirror.com"
            and value
            and key.lower() not in ("blobs", "download", "etag")
        ):
            raise ValueError("Unexpected public mirror query parameter")
    # Signed CDN query strings must arrive byte-for-byte unchanged.
    return URL(url, encoded=True)


@asynccontextmanager
async def public_get(
    client: aiohttp.ClientSession, url: str
) -> AsyncIterator[aiohttp.ClientResponse]:
    """Follow only validated targets, without relaying any caller headers."""
    try:
        previous_host = None
        for _ in range(6):
            target = _checked_url(url, previous_host)
            async with client.get(target, allow_redirects=False) as response:
                if response.status in _REDIRECTS:
                    location = response.headers.get("Location")
                    if not location:
                        raise ValueError("Public model redirect has no location")
                    previous_host = target.raw_host
                    url = urljoin(url, location)
                    continue
                if response.status != 200:
                    raise ValueError(
                        f"Public model download failed (HTTP {response.status})"
                    )
                yield response
                return
        raise ValueError("Too many public model redirects")
    except (aiohttp.ClientError, asyncio.TimeoutError):
        # Never echo a signed CDN URL into the model file state or Worker log.
        raise ValueError("Public model request failed or timed out") from None


async def public_json(
    client: aiohttp.ClientSession, url: str, max_bytes: int = 16 * 1024 * 1024
) -> dict:
    body = bytearray()
    async with public_get(client, url) as response:
        async for chunk in response.content.iter_chunked(65536):
            if len(body) + len(chunk) > max_bytes:
                raise ValueError("Public model metadata exceeds the size limit")
            body.extend(chunk)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise ValueError("Invalid public model metadata") from None
    if not isinstance(data, dict):
        raise ValueError("Invalid public model metadata")
    return data


def _validate_files(files: list) -> None:
    if not isinstance(files, list) or not files:
        raise ValueError("Public model has no files")
    seen = set()
    for entry in files:
        path = entry.get("rfilename") if isinstance(entry, dict) else None
        if (
            not isinstance(path, str)
            or any(part in ("", ".", "..") for part in path.split("/"))
            or path.split("/")[0] == ".tokenflash-revision"
            or re.search(r"[\\:\x00-\x1f\x7f]", path)
            or path in seen
        ):
            raise ValueError("Unsafe or duplicate public model file")
        seen.add(path)


async def public_manifest(
    client: aiohttp.ClientSession, repo_id: str, revision: str
) -> dict:
    """Only accept a complete, public repository at the exact commit requested."""
    if (
        not _REPO.fullmatch(repo_id)
        or any(segment in (".", "..") for segment in repo_id.split("/"))
        or not re.fullmatch(r"[a-f0-9]{40}", revision)
    ):
        raise ValueError("Expected a public model repository and commit")
    data = await public_json(
        client, f"{ENDPOINT}/api/models/{repo_id}/revision/{revision}?blobs=true"
    )
    if (
        data.get("id", data.get("modelId")) != repo_id
        or data.get("sha") != revision
        or data.get("private") is not False
        or data.get("gated")
    ):
        raise ValueError("Expected a public, ungated model at the specified commit")
    _validate_files(data.get("siblings"))
    return data
