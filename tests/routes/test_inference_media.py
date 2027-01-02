import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from PIL import Image
from starlette.datastructures import FormData

from tokenflash.api.auth import get_current_user
from tokenflash.api.exceptions import register_handlers
from tokenflash.api.middlewares import _MODEL_USAGE_PATHS
from tokenflash.routes import inference_media as media
from tokenflash.routes import openai
from tokenflash.schemas.model_usage import OperationEnum


@pytest.fixture(params=["/v1", "/v1-openai"])
def api(request, monkeypatch):
    app = FastAPI()
    register_handlers(app)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=9)
    prefix = request.param
    router = (
        openai.get_api_router() if prefix == "/v1" else openai.get_legacy_api_router()
    )
    app.include_router(router, prefix=prefix)
    proxy = AsyncMock(return_value=JSONResponse({"text": "OK"}))
    monkeypatch.setattr(openai, "_proxy_standard_request", proxy)
    return TestClient(app), prefix, proxy


def _parts(data):
    return [
        (options["name"], value.encode() if isinstance(value, str) else value)
        for options, _, value in data._fields
    ]


@pytest.mark.parametrize("operation", ["vad", "diarization"])
def test_audio_operation_keeps_files_and_repeated_fields(api, operation):
    client, prefix, proxy = api
    path = f"{prefix}/audio/{operation}"
    response = client.post(
        path,
        files=[
            ("file", ("sound.wav", b"wave", "audio/wav")),
            ("model", (None, "org/speech")),
            ("stream", (None, "true")),
            ("response_format", (None, "json")),
            ("language", (None, "other")),
            ("timestamp_granularities[]", (None, "word")),
            ("timestamp_granularities[]", (None, "character")),
        ],
    )
    assert response.status_code == 200
    _, user, endpoint, name, stream, body, payload = proxy.await_args.args
    assert (user.id, endpoint, name, stream, body) == (
        9,
        "audio/transcriptions",
        "org/speech",
        False,
        None,
    )
    assert _parts(payload) == [
        ("file", b"wave"),
        ("timestamp_granularities[]", b"word"),
        ("timestamp_granularities[]", b"character"),
        ("model", b"org/speech"),
        ("language", operation.encode()),
        ("response_format", b"verbose_json"),
    ]
    assert _MODEL_USAGE_PATHS[path][1] == OperationEnum.AUDIO_TRANSCRIPTION


def test_punctuation_translates_utf8_text_into_multipart(api):
    client, prefix, proxy = api
    response = client.post(
        f"{prefix}/text/punctuation",
        json={"model": "funasr", "text": "你好世界", "language": "vad"},
    )
    assert response.status_code == 200
    assert _parts(proxy.await_args.args[-1]) == [
        ("file", "你好世界".encode()),
        ("model", b"funasr"),
        ("language", b"punctuation"),
        ("response_format", b"verbose_json"),
    ]


@pytest.mark.parametrize(
    "endpoint,kwargs",
    [
        ("text/punctuation", {"json": {"model": "x", "text": "   "}}),
        ("text/punctuation", {"json": {"text": "hello"}}),
        ("text/punctuation", {"content": b"not JSON"}),
        ("audio/vad", {"data": {"model": "x", "file": "not a file"}}),
        ("audio/diarization", {"data": {"model": "x"}}),
        ("ocr/file_parse", {"data": {"model": "x"}}),
        (
            "ocr/file_parse",
            {"files": {"files": ("a.pdf", b"%PDF")}, "data": {"model": "x"}},
        ),
    ],
)
def test_incorrect_input_never_reaches_a_model(api, endpoint, kwargs):
    client, prefix, proxy = api
    response = client.post(f"{prefix}/{endpoint}", **kwargs)
    assert response.status_code == 400
    proxy.assert_not_awaited()


def _image():
    with io.BytesIO() as buf:
        Image.new("RGB", (180, 120), "white").save(buf, format="PNG")
        return buf.getvalue()


@pytest.mark.parametrize("endpoint", media.MEDIA_ENDPOINTS)
def test_aliases_cannot_bypass_inference_permissions(monkeypatch, endpoint):
    denied = AsyncMock(return_value=False)
    monkeypatch.setattr(openai.UserService, "model_allowed_for_user", denied)
    monkeypatch.setattr(openai, "async_session", MagicMock())
    monkeypatch.setattr(openai, "get_running_instance", AsyncMock())
    app = FastAPI()
    register_handlers(app)
    app.include_router(openai.get_api_router(), prefix="/v1")
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=41)
    if endpoint == "text/punctuation":
        kwargs = {"json": {"model": "hidden", "text": "hello"}}
    else:
        field = "files" if endpoint == media.OCR_ENDPOINT else "file"
        kwargs = {"data": {"model": "hidden"}, "files": {field: ("img.png", _image())}}
    response = TestClient(app).post(f"/v1/{endpoint}", **kwargs)
    assert response.status_code == 404
    denied.assert_awaited_once_with(model_name="hidden", user_id=41, api_key=None)
    openai.get_running_instance.assert_not_awaited()


@pytest.fixture
def document_api():
    app = FastAPI()
    register_handlers(app)
    calls = []

    async def dispatch(payload):
        calls.append(payload)
        content = (
            "<|box_start|>50 50 950 950<|box_end|><|ref_start|>text<|ref_end|>"
            if len(calls) % 2
            else "TokenFlash"
        )
        return (
            200,
            json.dumps(
                {
                    "choices": [
                        {"message": {"content": content}, "finish_reason": "stop"}
                    ],
                    "usage": {
                        "prompt_tokens": 3,
                        "completion_tokens": 4,
                        "total_tokens": 7,
                    },
                }
            ).encode(),
        )

    @app.post("/")
    async def parse(request: Request):
        name = await media.ocr_model_name(request)
        meta = {
            "document-a": {"tokenflash": {"ocr_profile": "mineru"}},
            "document-b": {"ocr_profile": "mineru"},
            "mineru-alias": {
                "tokenflash": {"ocr_profile": "deepseek"},
                "ocr_profile": "mineru",
            },
        }.get(name, {})
        request.state.model = SimpleNamespace(name=name, meta=meta)
        request.state.overridden_model_name = "resolved-target"
        return await media.parse_document(request, name, dispatch)

    return TestClient(app), calls


@pytest.mark.parametrize("model", ["mineru", "document-a", "document-b"])
def test_mineru_layout_and_text_use_the_same_authorized_target(document_api, model):
    client, calls = document_api
    response = client.post(
        "/",
        data={"model": model, "return_md": "false", "return_middle_json": "true"},
        files=[("files", (f"page{i}.png", _image())) for i in range(2)],
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["object"] == "ocr.file_parse"
    assert data["model"] == model
    assert data["text"] == "TokenFlash\n\nTokenFlash"
    assert "markdown" not in data and "md_content" not in data
    assert data["json"] == data["middle_json"] == {"pages": data["pages"]}
    assert data["pages"][0]["blocks"][0]["bbox"] == [0.05, 0.05, 0.95, 0.95]
    assert data["usage"]["total_tokens"] == 28
    assert [call["model"] for call in calls] == ["resolved-target"] * 4


@pytest.mark.parametrize(
    "model,content",
    [("chat", _image()), ("mineru-alias", _image()), ("mineru", b"bad")],
)
def test_mineru_rejects_wrong_model_or_damaged_image(document_api, model, content):
    client, calls = document_api
    response = client.post(
        "/", data={"model": model}, files={"files": ("a.png", content)}
    )
    assert response.status_code == 400
    assert not calls


def test_titles_and_middle_json_flag():
    data = media.format_pages(
        "mineru",
        [[{"type": "title", "content": "Header"}, {"type": "text", "content": "Text"}]],
        FormData({"return_middle_json": "0"}),
    )
    assert data["markdown"] == data["md_content"] == "# Header\n\nText"
    assert "middle_json" not in data and "json" not in data


@pytest.mark.parametrize(
    "fields,skipped",
    [
        ({}, []),
        ({"formula_enable": "false"}, ["equation", "formula_number"]),
        ({"table_enable": "0"}, ["table"]),
        (
            {"formula_enable": "off", "table_enable": "no"},
            ["table", "equation", "formula_number"],
        ),
    ],
)
def test_mineru_extraction_controls(fields, skipped):
    assert media._skip_extraction(FormData(fields)) == skipped
