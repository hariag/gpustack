"""Public model catalogs. Only metadata is read, never execute repo code."""

import asyncio
import hashlib
import json
import math
import os
import re
import time
from datetime import datetime, timezone
from typing import Optional

import httpx

from tokenflash.utils.url_security import validate_http_url

_REPO = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,120}")
_TAG = re.compile(r"[\w][\w.-]{0,127}", re.ASCII)
_SHA = re.compile("[a-fA-F0-9]{40}")
_MS = "https://modelscope.cn/api/v1/models"
_NGC = "https://api.ngc.nvidia.com/v2/search/catalog/resources/CONTAINER"
_HF = "https://huggingface.co/api/models"
_BASES = ("nim/nvidia/vllm-model-free-nim", "nim/nvidia/sglang-model-free-nim")
_TASKS = {
    "reranker": ("text-ranking", "rerank", "text-reranking", "re-ranking"),
    "embedding": (
        "feature-extraction",
        "sentence-embedding",
        "sentence-similarity",
        "embedding",
    ),
    "speech_to_text": (
        "automatic-speech-recognition",
        "auto-speech-recognition",
        "asr",
        "whisper",
    ),
    "text_to_speech": ("text-to-speech", "tts", "speech-synthesis"),
    "video": ("text-to-video", "image-to-video", "video-to-video"),
    "image": ("text-to-image", "image-to-image", "diffusers", "stable-diffusion"),
    "ocr": ("ocr", "document-question-answering", "text-recognition"),
    "decision": ("decision", "onejev"),
    "llm": (
        "text-generation",
        "image-text-to-text",
        "text2text-generation",
        "conversational",
        "chat",
        "instruct",
        "llm",
        "model-free-nim",
    ),
}
_cache = (0, [])
_lock = asyncio.Lock()


class CatalogError(Exception):
    """An upstream error safe to surface without URLs, headers or response bodies."""


def _valid_repo(name: str, nvcr: bool = False) -> bool:
    parts = name.split("/")
    if nvcr and (len(parts) != 3 or parts[0] != "nim"):
        return False
    return len(parts) in ((3,) if nvcr else (1, 2)) and all(
        _REPO.fullmatch(p) and ".." not in p and not p.endswith(".") for p in parts
    )


def _strings(values) -> list:
    if isinstance(values, str):
        values = [values]
    names = []
    for v in (values or [])[:96]:
        if isinstance(v, dict):
            v = v.get("Name") or v.get("name")
        if isinstance(v, str) and v.strip():
            names.append(v[:128])
    return names


def _category(repo: str, tags: list) -> list:
    for field in [" ".join(tags).lower(), repo.lower()]:
        for category, keys in _TASKS.items():
            if any(key in field for key in keys):
                return [category]
    return ["unknown"]


def _image(data: dict) -> Optional[dict]:
    key = data.get("resourceId", "")
    if not _valid_repo(key, True):
        return None
    attrs = {x["key"]: x.get("value") for x in data.get("attributes", [])}
    tag = attrs.get("latestTag") or "latest"
    image = None
    if key in _BASES:
        # Versioned reference for the public model-free release, never a moving tag.
        tag = "2.1.8"
        engine = key.split("/")[-1].split("-")[0].upper()
        image = os.getenv(f"TOKENFLASH_NIM_{engine}_IMAGE")
        if image:
            if not re.fullmatch(r"[A-Za-z0-9.-]+(?::\d+)?(?:/[\w.-]+)+:[\w.-]+", image):
                raise CatalogError("Invalid NIM registry configuration")
            tag = image.rsplit(":", 1)[1]
    if not _TAG.fullmatch(tag):
        return None
    tags = [
        v
        for x in data.get("labels", [])
        if x.get("key") in ("task", "useCase", "modelType", "category")
        for v in _strings(x.get("values"))
    ]
    return dict(
        id=key,
        source="nvcr",
        name=data.get("displayName") or key.split("/")[-1],
        author=key.split("/")[1],
        image_name=image or f"nvcr.io/{key}:{tag}",
        tag=tag,
        backend="Custom",
        categories=["llm"] if key in _BASES else _category(key, tags),
        tags=tags,
        description=(data.get("description") or "")[:1200],
        updated_at=data.get("dateModified"),
    )


def normalize(source: str, data: dict) -> Optional[dict]:
    if source == "nvcr":
        return _image(data)
    ms = source == "model_scope"
    if not ms and (data.get("private") or data.get("disabled")):
        return None
    key = (
        f"{data.get('Path', '')}/{data.get('Name', '')}"
        if ms
        else data.get("id") or data.get("modelId") or ""
    )
    if not _valid_repo(key):
        return None
    tags = _strings(data.get("Tasks") or data.get("pipeline_tag")) + _strings(
        data.get("Tags") or data.get("tags")
    )
    tags.extend(_strings(data.get("Libraries")))
    updated = data.get("LastUpdatedTime") or data.get("lastModified")
    if isinstance(updated, (int, float)):
        updated = datetime.fromtimestamp(updated, timezone.utc).isoformat()
    rev = data.get("sha") or data.get("Revision") or ""
    return dict(
        id=key,
        name=key.split("/")[-1],
        repo_id=key,
        source=source,
        tags=tags,
        author=key.partition("/")[0] if "/" in key else "",
        description=(data.get("Description") or data.get("description") or "")[:1200],
        license=data.get("LicenseName") or (data.get("cardData") or {}).get("license"),
        revision=rev if _SHA.fullmatch(rev) else None,
        updated_at=updated,
        downloads=data.get("Downloads", data.get("downloads")),
        likes=data.get("Stars", data.get("likes")),
        categories=_category(key, tags),
        is_gguf="gguf" in (key + " " + " ".join(tags)).lower(),
    )


async def _read(client, method, url, limit, **kwargs):
    try:
        async with client.stream(method, url, **kwargs) as response:
            if response.status_code != 200:
                raise CatalogError(f"Upstream HTTP {response.status_code}")
            body = bytearray()
            async for chunk in response.aiter_bytes(65536):
                if len(body) + len(chunk) > limit:
                    raise ValueError("Upstream response exceeds the size limit")
                body.extend(chunk)
            return bytes(body)
    except httpx.HTTPError as exc:
        raise CatalogError(
            "Catalog service unavailable. Check server connectivity."
        ) from exc


async def _get(client, url, method="GET", **kwargs):
    body = await _read(client, method, url, 12 * 1024**2, **kwargs)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise CatalogError("Invalid response from the catalog service") from exc
    if isinstance(data, dict) and "Code" in data:
        if data["Code"] != 200:
            raise CatalogError("ModelScope request failed")
        return data["Data"]
    return data


async def _images(client) -> list:
    global _cache
    async with _lock:
        if time.monotonic() < _cache[0]:
            return _cache[1]
        rows = {}
        for number in range(4):
            query = {"query": "nim", "pageSize": 500, "page": number}
            body = await _get(client, _NGC, params={"q": json.dumps(query)})
            for group in body["results"]:
                if group["groupValue"] != "CONTAINER":
                    continue
                for raw in group["resources"]:
                    row = _image(raw)
                    if row:
                        rows[row["id"]] = row
            if body["resultTotal"] <= (number + 1) * 500:
                break
        if not rows:
            raise CatalogError("No NIM images found in the public NGC catalog")
        _cache = (
            time.monotonic() + 600,
            sorted(rows.values(), key=lambda x: x["id"] not in _BASES),
        )
        return _cache[1]


def _items(raw, source):
    return [row for r in raw if (row := normalize(source, r))]


async def browse(
    client,
    source: str,
    search: str,
    categories: str,
    page: int,
    per_page: int,
    hf_url: str = _HF,
) -> dict:
    start = (page - 1) * per_page
    end = start + per_page
    wanted = set(categories.split(",")) if categories else set()
    if not wanted.issubset(_TASKS.keys() | {"unknown"}):
        raise ValueError("Unknown category")
    if source == "model_scope":
        payload = {"PageSize": per_page, "PageNumber": page, "Name": search}
        if wanted:
            values = [
                k
                for category in sorted(wanted)
                for k in _TASKS.get(category, ("unknown",))
            ]
            payload["Criterion"] = [
                {"category": "tasks", "predicate": "contains", "values": values}
            ]
        raw = await _get(
            client,
            "https://www.modelscope.cn/api/v1/dolphin/models",
            "PUT",
            json=payload,
        )
        result = raw["Model"]
        items = _items(result.get("Models") or [], source)
        total = int(result["TotalCount"])
    elif source == "huggingface":
        if start >= 999:
            raise ValueError("Refine the search to browse more results")
        end = min(end, 999)
        params = {
            "search": search,
            "limit": end + 1,
            "sort": "downloads",
            "direction": -1,
        }
        if len(wanted) == 1 and "unknown" not in wanted:
            params["pipeline_tag"] = _TASKS[next(iter(wanted))][0]
        rows = _items(await _get(client, hf_url, params=params), source)
        if len(wanted) > 1 or "unknown" in wanted:
            rows = [r for r in rows if wanted.intersection(r["categories"])]
        items, total = rows[start:end], min(len(rows), 999)
    else:
        rows = [
            r
            for r in await _images(client)
            if search.lower() in (r["image_name"] + " " + r["name"]).lower()
            and (not wanted or wanted.intersection(r["categories"]))
        ]
        items, total = rows[start:end], len(rows)
    return dict(
        items=items,
        pagination=dict(
            page=page,
            perPage=per_page,
            total=total,
            totalPage=math.ceil(total / per_page),
            **(
                {"capped": len(rows) > 999, "has_more": end < total}
                if source == "huggingface"
                else {}
            ),
        ),
    )


async def details(client, source: str, key: str, hf_url: str = _HF) -> dict:
    if not _valid_repo(key, source == "nvcr"):
        raise ValueError("Invalid model identifier")
    if source == "nvcr":
        row = next((r for r in await _images(client) if r["id"] == key), None)
    else:
        url = f"{_MS if source == 'model_scope' else hf_url}/{key}"
        data = await _get(client, url)
        row = normalize(source, data)
        if source == "model_scope" and row:
            ref = data.get("Revision") or "master"
            refs = (await _get(client, url + "/revisions")).get("RevisionMap", {})
            for branch in (refs.get("Branches") or []) + (refs.get("Tags") or []):
                if branch["Revision"] == ref and _SHA.fullmatch(
                    branch.get("Sha") or ""
                ):
                    row["revision"] = branch["Sha"]
    if not row or row["id"].lower() != key.lower():
        raise ValueError("Unknown model identifier")
    return row


async def import_yaml(client, url: str) -> dict:
    parsed = validate_http_url(
        url, allowed_schemes=("https",), allow_fragment=False, allow_query=False
    )
    if parsed.port not in (None, 443):
        raise ValueError("Only public HTTPS on port 443 is supported")
    data = await _read(client, "GET", url, 256 * 1024)
    text = data.decode("utf-8")
    if not text.strip() or "\x00" in text or text.lstrip().startswith("<"):
        raise ValueError("Expected UTF-8 YAML")
    return {"content": text, "sha256": hashlib.sha256(data).hexdigest()}
