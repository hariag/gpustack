import importlib.util
from pathlib import Path

PARAMS_PATH = (
    Path(__file__).resolve().parents[2]
    / "pack"
    / "tokenflash"
    / "funasr"
    / "transcription_params.py"
)


def _load_params_module():
    spec = importlib.util.spec_from_file_location(
        "vox_box_transcription_params", PARAMS_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeForm:
    def __init__(self, items):
        self._items = items

    def get(self, key, default=None):
        values = [value for item_key, value in self._items if item_key == key]
        return values[-1] if values else default

    def getlist(self, key):
        return [value for item_key, value in self._items if item_key == key]

    def multi_items(self):
        return list(self._items)


def test_transcription_router_preserves_backend_specific_multipart_fields():
    params = _load_params_module()
    form = FakeForm(
        [
            ("model", "paraformer"),
            ("file", object()),
            ("language", "zh"),
            ("prompt", "context"),
            ("temperature", "0"),
            ("timestamp_granularities", "segment"),
            ("response_format", "verbose_json"),
            ("enhance", "false"),
            ("enable_dedup", "true"),
            ("return_diagnostics", "true"),
            ("return_spk_embedding", "true"),
            ("hotword", "GPU 20"),
            ("postprocess_hotwords", "显卡=>GPU"),
        ]
    )

    kwargs = params.build_transcription_kwargs(form, "audio/wav")

    assert kwargs == {
        "content_type": "audio/wav",
        "enhance": "false",
        "enable_dedup": "true",
        "return_diagnostics": "true",
        "return_spk_embedding": "true",
        "hotword": "GPU 20",
        "postprocess_hotwords": "显卡=>GPU",
    }


def test_transcription_router_uses_last_value_for_repeated_backend_field():
    params = _load_params_module()
    form = FakeForm([("hotword", "first"), ("hotword", "second")])

    assert params.build_transcription_kwargs(form, "audio/wav")["hotword"] == "second"


def test_transcription_router_omits_unsupported_defaults_when_fields_are_absent():
    params = _load_params_module()

    assert params.parse_transcription_options(FakeForm([])) == {
        "language": None,
        "prompt": None,
        "temperature": None,
        "timestamp_granularities": None,
        "response_format": "json",
    }


def test_transcription_router_preserves_explicit_optional_fields():
    params = _load_params_module()
    form = FakeForm(
        [
            ("language", "zh"),
            ("prompt", "context"),
            ("temperature", "0.2"),
            ("timestamp_granularities", "segment"),
        ]
    )

    assert params.parse_transcription_options(form) == {
        "language": "zh",
        "prompt": "context",
        "temperature": 0.2,
        "timestamp_granularities": ["segment"],
        "response_format": "json",
    }
