"""Server-side CosyVoice3 voices scoped to one opted-in route and deployment."""

import base64
import io
import logging
import os
import wave
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from gpustack.api.exceptions import BadRequestException

logger = logging.getLogger(__name__)


class _Preset(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    name: Literal["tokenflash-female", "tokenflash-male"]
    transcript: str = Field(min_length=1, max_length=1024)
    wav: str = Field(min_length=64, max_length=1_500_000, repr=False)

    @field_validator("wav")
    @classmethod
    def check_audio(cls, value):
        # Only operator-provided inline PCM. Do not resolve a path or a URL
        # supplied by a caller or embedded in the preset file.
        with wave.open(io.BytesIO(base64.b64decode(value, validate=True))) as audio:
            frames = audio.getnframes()
            if (
                audio.getnchannels() != 1
                or audio.getsampwidth() != 2
                or audio.getframerate() != 16000
                or not 16000 <= frames <= 30 * 16000
                or len(audio.readframes(frames)) != frames * 2
            ):
                raise ValueError("Expected 1–30 seconds of mono 16 kHz PCM16")
        return value


class _Config(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    route_id: int = Field(gt=0)
    route_name: str = Field(min_length=1)
    model_id: int = Field(gt=0)
    model_name: str = Field(min_length=1)
    voices: list[_Preset] = Field(min_length=1, max_length=2)

    @field_validator("voices")
    @classmethod
    def distinct_names(cls, voices):
        if len({v.name for v in voices}) != len(voices):
            raise ValueError("Duplicate voice id")
        return voices


@lru_cache(maxsize=1)
def _presets():
    path = os.environ.get("TOKENFLASH_SPEECH_PRESETS")
    if not path:
        return None
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(3_100_001)
        if len(raw) > 3_100_000:
            raise ValueError("Preset file too large")
        return _Config.model_validate_json(raw)
    except (ValueError, OSError, EOFError, wave.Error):
        # Avoid including the configuration, which contains raw audio, in logs.
        logger.error("Invalid TokenFlash speech presets. Built-in voices disabled.")
        return None


def speech_meta(route):
    meta = getattr(route, "meta", None)
    config = _presets()
    if (
        not config
        or getattr(route, "id", None) != config.route_id
        or route.name != config.route_name
    ):
        return meta
    return {
        **(meta or {}),
        "tts_adapter": "cosyvoice3",
        "voices": [v.name for v in config.voices],
    }


def speech_payload(route, model, body):
    """Apply a local voice after authorization and actual target selection.

    Return a separate dispatch body so metering and request audit records do
    not acquire a copy of a server-side voice.
    """
    config = _presets()
    if (
        not config
        or not isinstance(body, dict)
        or getattr(route, "id", None) != config.route_id
        or route.name != config.route_name
        or getattr(model, "id", None) != config.model_id
        or getattr(model, "name", None) != config.model_name
    ):
        return body

    voice = body.get("voice")
    ref = body.get("ref_audio")
    text = body.get("ref_text")
    if ref or text:
        if not (
            isinstance(ref, str)
            and ref.strip()
            and isinstance(text, str)
            and text.strip()
        ):
            raise BadRequestException(
                message="Custom CosyVoice3 speech requires both ref_audio and ref_text.",
                is_openai_exception=True,
            )
        # Explicit samples win, including for clients that always send a default voice.
        return {key: value for key, value in body.items() if key != "voice"}

    if voice is None or voice == "":
        preset = config.voices[0]
    else:
        preset = next((v for v in config.voices if v.name == voice), None)
        if not preset:
            # The serving engine can have independently registered voices.
            return body
    data = {key: value for key, value in body.items() if key != "voice"}
    data["ref_audio"] = "data:audio/wav;base64," + preset.wav
    data["ref_text"] = preset.transcript
    return data
