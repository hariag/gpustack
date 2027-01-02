"""Adapters for non-streaming speech operations and MinerU document parsing."""

import asyncio
import io
import json
from typing import Awaitable, Callable, NoReturn

import aiohttp
import httpx
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.datastructures import FormData, UploadFile

from tokenflash.api.exceptions import BadRequestException, ServiceUnavailableException

AUDIO_OPERATIONS = {
    "audio/vad": "vad",
    "text/punctuation": "punctuation",
    "audio/diarization": "diarization",
}
OCR_ENDPOINT = "ocr/file_parse"
MEDIA_ENDPOINTS = (*AUDIO_OPERATIONS, OCR_ENDPOINT)
_MAX_FILES = 8
_MAX_UPLOAD = 32 * 1024 * 1024
_MAX_PIXELS = 20_000_000
_IMAGE_FORMATS = {"jpg", "jpeg", "png", "webp"}


def _invalid(message: str) -> NoReturn:
    raise BadRequestException(message=message, is_openai_exception=True)


def _model_name(data) -> str:
    name = data.get("model") if isinstance(data, (dict, FormData)) else None
    if not isinstance(name, str) or not name.strip():
        _invalid("Missing 'model' field")
    return name.strip()


async def _read_form(request: Request, max_files: int) -> FormData:
    try:
        form = await request.form(max_files=max_files)
    except Exception as exc:
        raise BadRequestException(
            message="Invalid multipart body or too many files",
            is_openai_exception=True,
        ) from exc
    if len(form.getlist("model")) > 1:
        _invalid("Only one 'model' is allowed")
    return form


async def prepare_audio_operation(
    request: Request, endpoint: str
) -> tuple[str, aiohttp.FormData]:
    """Translate the public operations into the FunASR transcription protocol."""
    operation = AUDIO_OPERATIONS[endpoint]
    payload = aiohttp.FormData(default_to_multipart=True)
    if operation == "punctuation":
        try:
            body = await request.json()
        except ValueError as exc:
            raise BadRequestException(
                message="Expected JSON with 'model' and 'text'",
                is_openai_exception=True,
            ) from exc
        name = _model_name(body)
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            _invalid("Missing or empty 'text' field")
        payload.add_field(
            "file",
            text.encode("utf-8"),
            filename="input.txt",
            content_type="application/octet-stream",
        )
    else:
        form = await _read_form(request, max_files=1)
        name = _model_name(form)
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or len(form.getlist("file")) != 1:
            _invalid("Expected one 'file' field")
        content = await upload.read()
        if not content:
            _invalid("Empty 'file' field")
        payload.add_field(
            "file",
            content,
            filename=upload.filename or "input.wav",
            content_type=upload.content_type or "application/octet-stream",
        )
        for key, value in form.multi_items():
            if key not in {"file", "model", "language", "response_format", "stream"}:
                payload.add_field(key, value)
    payload.add_field("model", name)
    payload.add_field("language", operation)
    payload.add_field("response_format", "verbose_json")
    return name, payload


async def ocr_model_name(request: Request) -> str:
    form = await _read_form(request, max_files=_MAX_FILES)
    name = _model_name(form)
    files = form.getlist("files")
    if not files:
        _invalid("Missing 'files' field")
    total = 0
    for upload in files:
        if not isinstance(upload, UploadFile):
            _invalid("Expected images in 'files'")
        if (upload.filename or "").split(".")[-1].lower() not in _IMAGE_FORMATS:
            _invalid("MinerU accepts JPG, PNG and WebP images only")
        total += upload.size or 0
    if total > _MAX_UPLOAD:
        _invalid("Images must total at most 32 MiB")
    return name


def _decode_image(content: bytes):
    from PIL import Image

    try:
        with Image.open(io.BytesIO(content), formats=["JPEG", "PNG", "WEBP"]) as img:
            if img.width * img.height > _MAX_PIXELS:
                _invalid("Image dimensions exceed 20 megapixels")
            return img.convert("RGB")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise BadRequestException(
            message="Invalid or damaged image", is_openai_exception=True
        ) from exc


def _enabled(form: FormData, key: str) -> bool:
    return str(form.get(key, "true")).lower() in {"1", "true", "yes", "on"}


def format_pages(model: str, results: list, form: FormData) -> dict:
    pages = []
    for number, result in enumerate(results, start=1):
        blocks = [
            {
                key: block[key]
                for key in ("type", "bbox", "angle", "content", "merge_prev")
                if key in block
            }
            for block in result
        ]
        markdown = "\n\n".join(
            (
                f"# {block['content']}"
                if block.get("type") in {"title", "section_header"}
                else block["content"]
            )
            for block in blocks
            if block.get("content")
        )
        pages.append({"page": number, "blocks": blocks, "markdown": markdown})
    text = "\n\n".join(p["markdown"] for p in pages if p["markdown"])
    data = {"pages": pages}
    response = {
        "object": "ocr.file_parse",
        "model": model,
        "data": data,
        "pages": pages,
        "text": text,
    }
    if _enabled(form, "return_md"):
        response.update(markdown=text, md_content=text)
    if _enabled(form, "return_middle_json"):
        response.update(middle_json=data, json=data)
    return response


class _WorkerTransport(httpx.AsyncBaseTransport):
    """Keep layout detection and all region requests on the authorized worker."""

    def __init__(self, dispatch: Callable[[dict], Awaitable[tuple[int, bytes]]]):
        self.dispatch = dispatch
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        status, body = await self.dispatch(json.loads(request.content))
        response = httpx.Response(status, content=body, request=request)
        if response.is_success:
            usage = response.json().get("usage") or {}
            for key in self.usage:
                self.usage[key] += usage.get(key) or 0
        return response


def _mineru_client(model: str, http: httpx.AsyncClient):
    from loguru import logger as sdk_logger

    # The SDK can log document contents and recognized equations at debug level.
    sdk_logger.disable("mineru_vl_utils")
    from mineru_vl_utils import MinerUClient
    from mineru_vl_utils.vlm_client.http_client import HttpVlmClient

    class RoutedClient(HttpVlmClient):
        async def _aio_client(self):
            return http

    # No direct sockets, user-selected URLs or separate model-discovery requests.
    options = {
        "server_url": "http://worker.invalid/v1/",
        "model_name": model,
        "skip_model_name_checking": True,
        "max_concurrency": 4,
    }
    client = MinerUClient(backend="http-client", use_tqdm=False, **options)
    client.client = RoutedClient(
        system_prompt=client.client.system_prompt,
        allow_truncated_content=True,
        **options,
    )
    return client


def _skip_extraction(form: FormData) -> list[str]:
    skip = []
    if not _enabled(form, "table_enable"):
        skip.append("table")
    if not _enabled(form, "formula_enable"):
        skip.extend(["equation", "formula_number"])
    return skip


async def parse_document(
    request: Request,
    name: str,
    dispatch: Callable[[dict], Awaitable[tuple[int, bytes]]],
) -> JSONResponse:
    model = request.state.model
    meta = model.meta if isinstance(model.meta, dict) else {}
    capabilities = meta.get("tokenflash")
    if not isinstance(capabilities, dict):
        capabilities = {}
    profile = capabilities.get("ocr_profile") or meta.get("ocr_profile")
    if profile != "mineru" and (profile or "mineru" not in model.name.lower()):
        _invalid("The /ocr/file_parse endpoint requires a MinerU model")
    form = await request.form()
    skip = _skip_extraction(form)
    transport = _WorkerTransport(dispatch)
    results = []
    async with httpx.AsyncClient(transport=transport, trust_env=False) as http:
        client = _mineru_client(request.state.overridden_model_name or model.name, http)
        for upload in form.getlist("files"):
            image = await asyncio.to_thread(_decode_image, await upload.read())
            try:
                blocks = await client.aio_two_step_extract(image, not_extract_list=skip)
                results.append([dict(block) for block in blocks])
            except asyncio.TimeoutError:
                raise
            except Exception as exc:
                raise ServiceUnavailableException(
                    message="MinerU could not parse the document",
                    is_openai_exception=True,
                ) from exc
            finally:
                image.close()
    response = format_pages(name, results, form)
    response["usage"] = transport.usage
    return JSONResponse(response)
