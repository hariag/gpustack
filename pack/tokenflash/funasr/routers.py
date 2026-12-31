import asyncio
import functools
import mimetypes
import os
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from vox_box.backends.stt.base import STTBackend
from vox_box.backends.tts.base import TTSBackend
from vox_box.server.model import get_model_instance
from vox_box.server.transcription_params import (
    InvalidAudioError,
    build_transcription_kwargs,
    parse_transcription_options,
)

router = APIRouter()


def get_request_worker_count():
    value = os.environ.get(
        "VOX_BOX_REQUEST_WORKERS",
        os.environ.get("TOKENFLASH_VOX_BOX_REQUEST_WORKERS", "4"),
    )
    try:
        workers = int(value)
    except (TypeError, ValueError):
        return 4
    return workers if workers > 0 else 4


executor = ThreadPoolExecutor(max_workers=get_request_worker_count())

MAX_UPLOAD_FILE_SIZE_BYTES = 1 * 1024**3

ALLOWED_SPEECH_OUTPUT_AUDIO_TYPES = {
    "mp3",
    "opus",
    "aac",
    "flac",
    "wav",
    "pcm",
}


class SpeechRequest(BaseModel):
    model: str
    input: str
    voice: str
    response_format: str = "mp3"
    speed: float = 1.0


@router.post("/v1/audio/speech")
async def speech(request: SpeechRequest):
    try:
        if (
            request.response_format
            and request.response_format not in ALLOWED_SPEECH_OUTPUT_AUDIO_TYPES
        ):
            return HTTPException(
                status_code=400,
                detail=f"Unsupported audio format: {request.response_format}",
            )

        if request.speed < 0.25 or request.speed > 2:
            return HTTPException(
                status_code=400, detail="Speed must be between 0.25 and 2"
            )

        model_instance: TTSBackend = get_model_instance()
        if not isinstance(model_instance, TTSBackend):
            return HTTPException(
                status_code=400, detail="Model instance does not support speech API"
            )

        func = functools.partial(
            model_instance.speech,
            request.input,
            request.voice,
            request.speed,
            request.response_format,
        )

        loop = asyncio.get_event_loop()
        audio_file = await loop.run_in_executor(
            executor,
            func,
        )

        media_type = get_media_type(request.response_format)
        return FileResponse(audio_file, media_type=media_type)
    except Exception as e:
        return HTTPException(status_code=500, detail=f"Failed to generate speech, {e}")


# ref: https://github.com/LMS-Community/slimserver/blob/public/10.0/types.conf
ALLOWED_TRANSCRIPTIONS_INPUT_AUDIO_FORMATS = {
    # flac
    "audio/flac",
    "audio/x-flac",
    # mp3
    "audio/mpeg",
    "audio/x-mpeg",
    "audio/mp3",
    "audio/mp3s",
    "audio/mpeg3",
    "audio/mpg",
    # mp4
    "audio/m4a",
    "audio/x-m4a",
    "audio/mp4",
    # mpeg
    "audio/mpga",
    # aac
    "audio/aac",
    "audio/x-aac",
    # wma
    "audio/wma",
    "audio/x-ms-wma",
    "audio/x-ms-wax",
    # opus
    "audio/opus",
    "audio/x-opus+ogg",
    # ogg
    "audio/ogg",
    "audio/x-ogg",
    # wav
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    # webm
    "video/webm",
    "audio/webm",
    # file
    "application/octet-stream",
}

ALLOWED_TRANSCRIPTIONS_OUTPUT_FORMATS = {"json", "text", "srt", "vtt", "verbose_json"}


@router.post("/v1/audio/transcriptions")
async def transcribe(request: Request):
    try:
        form = await request.form()
        keys = form.keys()
        if "file" not in keys:
            raise HTTPException(status_code=400, detail="Field file is required")

        file: UploadFile = form[
            "file"
        ]  # flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, or webm
        file_content_type = (
            (
                file.content_type
                or mimetypes.guess_type(file.filename or "")[0]
                or "application/octet-stream"
            )
            .split(";", 1)[0]
            .strip()
            .lower()
        )
        if file_content_type not in ALLOWED_TRANSCRIPTIONS_INPUT_AUDIO_FORMATS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file format: {file_content_type}",
            )

        audio_bytes = await file.read()
        if not audio_bytes:
            raise HTTPException(status_code=400, detail="Uploaded audio is empty")
        if len(audio_bytes) > MAX_UPLOAD_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=400, detail="Uploaded audio exceeds the 1 GiB limit"
            )
        options = parse_transcription_options(form)
        language = options["language"]
        prompt = options["prompt"]
        temperature = options["temperature"]
        if temperature is not None and not (0 <= temperature <= 1):
            raise HTTPException(
                status_code=400, detail="Temperature must be between 0 and 1"
            )

        timestamp_granularities = options["timestamp_granularities"]
        response_format = options["response_format"]
        if response_format not in ALLOWED_TRANSCRIPTIONS_OUTPUT_FORMATS:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported response_format: {response_format}",
            )

        model_instance: STTBackend = get_model_instance()
        if not isinstance(model_instance, STTBackend):
            raise HTTPException(
                status_code=400,
                detail="Model instance does not support transcriptions API",
            )

        kwargs = build_transcription_kwargs(form, file_content_type)
        func = functools.partial(
            model_instance.transcribe,
            audio_bytes,
            language,
            prompt,
            temperature,
            timestamp_granularities,
            response_format,
            **kwargs,
        )

        loop = asyncio.get_event_loop()
        data = await loop.run_in_executor(
            executor,
            func,
        )

        if response_format == "json":
            return {"text": data}
        elif response_format == "text":
            return data
        else:
            return data
    except HTTPException:
        raise
    except InvalidAudioError as e:
        raise HTTPException(status_code=400, detail=f"Invalid audio, {e}") from e
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Failed to transcribe audio, {e}"
        ) from e


@router.get("/health")
async def health():
    model_instance = get_model_instance()
    if model_instance is None or (not model_instance.is_load()):
        raise HTTPException(status_code=503, detail="Loading model")
    return build_health_payload(model_instance)


def build_health_payload(model_instance):
    loaded_model = getattr(model_instance, "_model", None)
    speaker_model = getattr(model_instance, "spk_model", None)
    if speaker_model is None:
        speaker_model = getattr(loaded_model, "spk_model", None)
    return {
        "status": "healthy",
        "model_loaded": True,
        "spk_model_loaded": speaker_model is not None,
        "gpu": os.environ.get("CUDA_VISIBLE_DEVICES", "default"),
    }


@router.get("/v1/models")
async def get_model_list():
    model_instance = get_model_instance()
    if model_instance is None:
        return []
    return {"object": "list", "data": [model_instance.model_info()]}


@router.get("/v1/models/{model_id}")
async def get_model_info(model_id: str):
    model_instance = get_model_instance()
    if model_instance is None:
        return {}
    return model_instance.model_info()


@router.get("/v1/languages")
async def get_languages():
    model_instance = get_model_instance()
    if model_instance is None:
        return {}
    return {
        "languages": model_instance.model_info().get("languages", []),
    }


@router.get("/v1/voices")
async def get_voice():
    model_instance = get_model_instance()
    if model_instance is None:
        return {}
    return {
        "voices": model_instance.model_info().get("voices", []),
    }


def get_media_type(response_format) -> str:
    if response_format == "mp3":
        media_type = "audio/mpeg"
    elif response_format == "opus":
        media_type = "audio/ogg;codec=opus"
    elif response_format == "aac":
        media_type = "audio/aac"
    elif response_format == "flac":
        media_type = "audio/x-flac"
    elif response_format == "wav":
        media_type = "audio/wav"
    elif response_format == "pcm":
        media_type = "audio/pcm"
    else:
        raise Exception(
            f"Invalid response_format: '{response_format}'", param="response_format"
        )

    return media_type
