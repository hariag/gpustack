"""Server-side CosyVoice3 voices scoped to one opted-in route and deployment."""

import base64
import io
import logging
import os
import re
import wave
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlmodel import select

from tokenflash.api.exceptions import BadRequestException
from tokenflash.schemas.model_routes import ModelRouteTarget, TargetStateEnum
from tokenflash.schemas.models import Model

logger = logging.getLogger(__name__)

_ALLOWED_REF_AUDIO_SUBTYPES = frozenset(
    {
        "wav",
        "x-wav",
        "wave",
        "mpeg",
        "mp3",
        "ogg",
        "flac",
        "webm",
        "mp4",
        "aac",
        "pcm",
    }
)
_REF_AUDIO_DATA_URI_RE = re.compile(
    r"^data:audio/([a-z0-9.+-]+);base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)
_MAX_CALLER_REF_AUDIO_BYTES = 15 * 1024 * 1024


def validate_caller_ref_audio(ref_audio: Any) -> str:
    """Validate caller-supplied reference audio as a bounded base64 data URI.

    Rejects HTTP(S) URLs, file URIs, filesystem paths, malformed base64, and
    oversized payloads so inference engines never fetch external URLs or read
    local worker files on a caller's behalf.
    """
    if not isinstance(ref_audio, str) or not ref_audio.strip():
        raise BadRequestException(
            message="ref_audio must be a non-empty base64 audio data URI.",
            is_openai_exception=True,
        )
    candidate = ref_audio.strip()
    match = _REF_AUDIO_DATA_URI_RE.match(candidate)
    if match is None:
        raise BadRequestException(
            message="ref_audio must use the format data:audio/<type>;base64,<data>.",
            is_openai_exception=True,
        )
    subtype = match.group(1).lower()
    if subtype not in _ALLOWED_REF_AUDIO_SUBTYPES:
        raise BadRequestException(
            message=f"Unsupported ref_audio MIME subtype: {subtype}.",
            is_openai_exception=True,
        )
    encoded = "".join(match.group(2).split())
    # Fast upper-bound check before allocating the decoded buffer.
    if (len(encoded) * 3) // 4 > _MAX_CALLER_REF_AUDIO_BYTES + 2:
        raise BadRequestException(
            message="ref_audio exceeds the 15 MiB size limit.",
            is_openai_exception=True,
        )
    try:
        decoded = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise BadRequestException(
            message="ref_audio contains invalid base64 data.",
            is_openai_exception=True,
        ) from None
    if not decoded or len(decoded) > _MAX_CALLER_REF_AUDIO_BYTES:
        raise BadRequestException(
            message="ref_audio must be between 1 byte and 15 MiB.",
            is_openai_exception=True,
        )
    return f"data:audio/{subtype};base64,{encoded}"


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


def _matches_route(route, config):
    return (
        config is not None
        and getattr(route, "id", None) == config.route_id
        and route.name == config.route_name
    )


async def speech_presets_available(session, routes) -> bool:
    """Verify the one configured route, once per list or speech dispatch."""
    config = _presets()
    if not config or not any(_matches_route(route, config) for route in routes):
        return False

    # The dispatch resolver only returns active local targets. Include providers
    # and unavailable targets here, so a mixed route cannot advertise a preset
    # that would stop working after a failover.
    statement = (
        select(
            Model.id, Model.name, ModelRouteTarget.state, ModelRouteTarget.provider_id
        )
        .select_from(ModelRouteTarget)
        .outerjoin(
            Model,
            (Model.id == ModelRouteTarget.model_id) & Model.deleted_at.is_(None),
        )
        .where(
            ModelRouteTarget.route_id == config.route_id,
            ModelRouteTarget.deleted_at.is_(None),
        )
        .limit(2)
    )
    targets = (await session.exec(statement)).all()
    return len(targets) == 1 and targets[0] == (
        config.model_id,
        config.model_name,
        TargetStateEnum.ACTIVE,
        None,
    )


def speech_meta(route, *, available: bool = False):
    meta = getattr(route, "meta", None)
    config = _presets()
    if not available or not _matches_route(route, config):
        return meta
    return {
        **(meta or {}),
        "tts_adapter": "cosyvoice3",
        "voices": [v.name for v in config.voices],
    }


def speech_payload(route, model, body, *, available: bool = False):
    """Apply a local voice after authorization and actual target selection.

    Validate caller-supplied ``ref_audio`` on every speech route so inference
    engines never fetch arbitrary URLs or read local worker files. Return a
    separate dispatch body so metering and request audit records do not acquire
    a copy of a server-side voice.
    """
    if isinstance(body, dict) and body.get("ref_audio") is not None:
        raw_ref = body.get("ref_audio")
        if raw_ref != "":
            validated_ref = validate_caller_ref_audio(raw_ref)
            body = {**body, "ref_audio": validated_ref}

    config = _presets()
    if not isinstance(body, dict) or not _matches_route(route, config):
        return body

    voice = body.get("voice")
    ref = body.get("ref_audio")
    text = body.get("ref_text")
    matches_model = (
        getattr(model, "id", None) == config.model_id
        and getattr(model, "name", None) == config.model_name
    )
    if ref or text:
        if not matches_model:
            return body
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

    preset = None
    if available and matches_model:
        preset = (
            config.voices[0]
            if voice is None or voice == ""
            else next((v for v in config.voices if v.name == voice), None)
        )
    if not preset:
        if voice in ("tokenflash-female", "tokenflash-male"):
            raise BadRequestException(
                message=(
                    "This voice preset is unavailable for the current deployment. "
                    "Refresh the model list and select an available voice."
                ),
                is_openai_exception=True,
            )
        # The serving engine can have independently registered voices.
        return body
    data = {key: value for key, value in body.items() if key != "voice"}
    data["ref_audio"] = "data:audio/wav;base64," + preset.wav
    data["ref_text"] = preset.transcript
    return data
