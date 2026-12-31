"""Multipart parameter handling shared by the Vox-box transcription router."""


class InvalidAudioError(ValueError):
    """Raised when uploaded audio cannot be decoded or validated."""


_FIXED_TRANSCRIPTION_FIELDS = frozenset(
    {
        "file",
        "model",
        "language",
        "prompt",
        "temperature",
        "timestamp_granularities",
        "timestamp_granularities[]",
        "response_format",
        "content_type",
    }
)


def parse_transcription_options(form) -> dict:
    """Parse optional OpenAI transcription fields without inventing defaults.

    FunASR does not support ``timestamp_granularities`` or the LLM-only
    ``prompt``/``temperature`` controls for this model.  An omitted multipart
    field must therefore remain ``None`` instead of becoming an empty list or
    ``0`` in the generic router.
    """

    raw_temperature = form.get("temperature")
    temperature = None if raw_temperature in (None, "") else float(raw_temperature)
    timestamp_granularities = (
        form.getlist("timestamp_granularities")
        or form.getlist("timestamp_granularities[]")
        or None
    )
    return {
        "language": form.get("language"),
        "prompt": form.get("prompt"),
        "temperature": temperature,
        "timestamp_granularities": timestamp_granularities,
        "response_format": form.get("response_format") or "json",
    }


def build_transcription_kwargs(form, file_content_type: str) -> dict:
    """Keep backend-specific multipart fields when calling ``STTBackend``.

    The router owns the standard OpenAI transcription arguments above. Every
    other scalar form value is deliberately forwarded so a backend can expose
    optional controls without requiring a new generic router field each time.
    """

    kwargs = {"content_type": file_content_type}
    for key, value in form.multi_items():
        if key in _FIXED_TRANSCRIPTION_FIELDS:
            continue
        kwargs[key] = value
    return kwargs
