import base64
import io
import json
import wave
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tokenflash.api.exceptions import BadRequestException
from tokenflash.routes import speech_presets as voices


def pcm(samplerate=16000, frames=32000):
    dest = io.BytesIO()
    with wave.open(dest, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(samplerate)
        writer.writeframes(b"\0\0" * frames)
    return base64.b64encode(dest.getvalue()).decode()


@pytest.fixture
def setting(tmp_path, monkeypatch):
    path = tmp_path / "voices.json"
    config = {
        "model_id": 1,
        "model_name": "actor",
        "route_id": 8,
        "route_name": "public-route",
        "voices": [
            {"name": "tokenflash-female", "transcript": "One", "wav": pcm()},
            {"name": "tokenflash-male", "transcript": "Two", "wav": pcm(frames=16000)},
        ],
    }
    path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("TOKENFLASH_SPEECH_PRESETS", str(path))
    voices._presets.cache_clear()
    yield SimpleNamespace(
        path=path,
        config=config,
        route=SimpleNamespace(id=8, name="public-route", meta={"length": 2048}),
        model=SimpleNamespace(id=1, name="actor"),
    )
    voices._presets.cache_clear()


def test_metadata_exposes_only_identifiers(setting):
    old = deepcopy(setting.route.meta)
    meta = voices.speech_meta(setting.route, available=True)
    assert meta == {
        **old,
        "tts_adapter": "cosyvoice3",
        "voices": ["tokenflash-female", "tokenflash-male"],
    }
    assert setting.route.meta == old


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "targets,expected",
    [
        ([(1, "actor", "active", None)], True),
        ([], False),
        ([(9, "actor", "active", None)], False),
        ([(1, "other", "active", None)], False),
        ([(1, "actor", "unavailable", None)], False),
        ([(None, None, "active", 42)], False),
        ([(None, None, "active", None)], False),
        ([(1, "actor", "active", None), (9, "next", "unavailable", None)], False),
        ([(1, "actor", "active", None), (None, None, "active", 42)], False),
    ],
)
async def test_only_one_matching_target_advertises_presets(setting, targets, expected):
    result = SimpleNamespace(all=lambda: targets)
    session = SimpleNamespace(exec=AsyncMock(return_value=result))
    other = SimpleNamespace(id=91, name="public-route", meta={"voices": ["native"]})
    assert not await voices.speech_presets_available(session, [other])
    session.exec.assert_not_awaited()
    available = await voices.speech_presets_available(session, [other, setting.route])
    session.exec.assert_awaited_once()
    assert available is expected
    meta = voices.speech_meta(setting.route, available=available)
    assert ("voices" in meta) is expected
    assert voices.speech_meta(other, available=available) == other.meta


@pytest.mark.parametrize(
    "voice,index",
    [(None, 0), ("", 0), ("tokenflash-male", 1), ("tokenflash-female", 0)],
)
def test_selection_is_private_and_preserves_input(setting, voice, index):
    body = {"input": "今天天气不错", "model": "actor", "response_format": "mp3"}
    if voice is not None:
        body["voice"] = voice
    before = deepcopy(body)
    result = voices.speech_payload(setting.route, setting.model, body, available=True)
    assert before == body
    assert "voice" not in result and result["input"] == body["input"]
    expected = setting.config["voices"][index]
    assert result["ref_text"] == expected["transcript"]
    assert result["ref_audio"] == "data:audio/wav;base64," + expected["wav"]


@pytest.mark.parametrize(
    "obj,field,value",
    [
        ("route", "id", 2),
        ("route", "name", "alias"),
        ("model", "id", 99),
        ("model", "name", "other"),
    ],
)
def test_no_reference_leaks_to_another_route_or_target(setting, obj, field, value):
    body = {"input": "Test", "voice": "tokenflash-male"}
    setattr(getattr(setting, obj), field, value)
    if obj == "route":
        assert voices.speech_meta(setting.route, available=True) == setting.route.meta
        result = voices.speech_payload(
            setting.route, setting.model, body, available=True
        )
        assert result is body
    else:
        with pytest.raises(BadRequestException) as exc:
            voices.speech_payload(setting.route, setting.model, body, available=True)
        assert "voice preset is unavailable" in exc.value.message
    assert "ref_audio" not in body


@pytest.mark.parametrize("voice", ["tokenflash-female", "tokenflash-male"])
def test_stale_preset_does_not_reach_a_mixed_route(setting, voice):
    body = {"input": "Test", "voice": voice}
    with pytest.raises(BadRequestException) as exc:
        voices.speech_payload(setting.route, setting.model, body, available=False)
    assert exc.value.status_code == 400
    assert "voice preset is unavailable" in exc.value.message
    assert body == {"input": "Test", "voice": voice}


def test_removed_preset_and_native_speaker(setting):
    setting.config["voices"].pop()
    setting.path.write_text(json.dumps(setting.config), encoding="utf-8")
    with pytest.raises(BadRequestException):
        voices.speech_payload(
            setting.route, setting.model, {"voice": "tokenflash-male"}, available=True
        )
    for body in ({"input": "Test"}, {"voice": "native"}):
        result = voices.speech_payload(
            setting.route, setting.model, body, available=False
        )
        assert result is body


@pytest.mark.parametrize(
    "body",
    [
        {"ref_text": "word"},
        {"ref_audio": "data:..."},
        {"ref_audio": "data:...", "ref_text": "  "},
    ],
)
def test_custom_audio_requires_transcript(setting, body):
    with pytest.raises(BadRequestException):
        voices.speech_payload(setting.route, setting.model, body, available=True)


def test_uploaded_speakers_and_custom_samples(setting):
    native = {"voice": "native-voice"}
    result = voices.speech_payload(setting.route, setting.model, native, available=True)
    assert result is native
    valid_wav = "data:audio/wav;base64," + pcm(frames=16000)
    custom = {"ref_audio": valid_wav, "ref_text": "Custom"}
    result = voices.speech_payload(
        setting.route,
        setting.model,
        dict(**custom, voice="tokenflash-male"),
        available=True,
    )
    assert result == custom


@pytest.mark.parametrize(
    "bad_ref",
    [
        "http://169.254.169.254/latest/meta-data/",
        "https://example.com/voice.wav",
        "file:///etc/passwd",
        "/etc/passwd",
        "data:text/plain;base64,aGVsbG8=",
        "data:audio/svg+xml;base64,PHN2Zz48L3N2Zz4=",
        "data:audio/wav;base64,!!!not-base64!!!",
    ],
)
def test_ref_audio_rejects_urls_paths_and_invalid_data_uris(
    setting, bad_ref, monkeypatch
):
    body = {"ref_audio": bad_ref, "ref_text": "Custom"}
    with pytest.raises(BadRequestException):
        voices.speech_payload(setting.route, setting.model, body)

    # Also rejected on non-preset routes and when presets are unconfigured.
    monkeypatch.delenv("TOKENFLASH_SPEECH_PRESETS")
    voices._presets.cache_clear()
    with pytest.raises(BadRequestException):
        voices.speech_payload(
            SimpleNamespace(id=999, name="other"),
            SimpleNamespace(id=888, name="other"),
            body,
        )


@pytest.mark.parametrize(
    "error",
    [
        "empty",
        "missing",
        "duplicate",
        "base64",
        "short",
        "sample_rate",
        "truncated",
        "unsupported",
    ],
)
def test_invalid_configuration_disables_presets(setting, error, caplog, monkeypatch):
    config = setting.config
    voice = config['voices'][0]
    voice['transcript'] = "never print this"
    if error == "empty":
        monkeypatch.delenv("TOKENFLASH_SPEECH_PRESETS")
    if error == "duplicate":
        config["voices"][1]["name"] = voice["name"]
    if error == "base64":
        voice["wav"] = "http://invalid/" * 20
    if error == "short":
        voice["wav"] = pcm(frames=100)
    if error == "sample_rate":
        voice["wav"] = pcm(samplerate=24000)
    if error == "truncated":
        voice["wav"] = voice["wav"][:-400]
    if error == "unsupported":
        voice["wav"] = base64.b64encode(b"\x00" * 512).decode()
    setting.path.write_text(json.dumps(config), encoding="utf-8")
    if error == "missing":
        setting.path.unlink()
    assert voices.speech_meta(setting.route, available=False) == setting.route.meta
    data = {"input": "Test"}
    result = voices.speech_payload(setting.route, setting.model, data, available=False)
    assert result is data
    assert voice['transcript'] not in caplog.text
