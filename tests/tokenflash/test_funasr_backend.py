import json
import importlib.util
import threading
import time
import sys
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND_PATH = (
    Path(__file__).resolve().parents[2] / "pack" / "tokenflash" / "funasr" / "funasr.py"
)
ENHANCER_PATH = (
    Path(__file__).resolve().parents[2]
    / "pack"
    / "tokenflash"
    / "funasr"
    / "asr_enhancer.py"
)
ESTIMATOR_PATH = (
    Path(__file__).resolve().parents[2]
    / "pack"
    / "tokenflash"
    / "funasr"
    / "estimator_funasr.py"
)


def _load_backend(monkeypatch):
    vox_box = types.ModuleType("vox_box")
    backends = types.ModuleType("vox_box.backends")
    stt = types.ModuleType("vox_box.backends.stt")
    base = types.ModuleType("vox_box.backends.stt.base")

    class STTBackend:
        pass

    base.STTBackend = STTBackend

    config = types.ModuleType("vox_box.config.config")
    config.BackendEnum = SimpleNamespace(FUN_ASR="FunASR")
    config.TaskTypeEnum = SimpleNamespace(STT="stt")
    config.Config = object

    audio = types.ModuleType("vox_box.utils.audio")
    audio.convert = lambda path, *_args: path
    log = types.ModuleType("vox_box.utils.log")
    log.log_method = lambda function: function
    model = types.ModuleType("vox_box.utils.model")
    model.create_model_dict = lambda *args, **kwargs: {}

    module_map = {
        "vox_box": vox_box,
        "vox_box.backends": backends,
        "vox_box.backends.stt": stt,
        "vox_box.backends.stt.base": base,
        "vox_box.config": types.ModuleType("vox_box.config"),
        "vox_box.config.config": config,
        "vox_box.utils": types.ModuleType("vox_box.utils"),
        "vox_box.utils.audio": audio,
        "vox_box.utils.log": log,
        "vox_box.utils.model": model,
    }
    for name, value in module_map.items():
        monkeypatch.setitem(sys.modules, name, value)

    enhancer_spec = importlib.util.spec_from_file_location(
        "asr_enhancer", ENHANCER_PATH
    )
    enhancer = importlib.util.module_from_spec(enhancer_spec)
    monkeypatch.setitem(sys.modules, "asr_enhancer", enhancer)
    enhancer_spec.loader.exec_module(enhancer)

    spec = importlib.util.spec_from_file_location("funasr_backend", BACKEND_PATH)
    backend = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backend)
    monkeypatch.setattr(
        backend.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(stdout="1\n"),
    )
    return backend


def test_finds_vad_punc_and_speaker_submodels(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    for name in ("fsmn-vad", "ct-punc", "campplus"):
        (tmp_path / name).mkdir()

    found = backend.find_auxiliary_models(str(tmp_path))

    assert found == {
        "vad": str(tmp_path / "fsmn-vad"),
        "punc": str(tmp_path / "ct-punc"),
        "spk": str(tmp_path / "campplus"),
    }


def _write_funasr_configuration(directory, *, architecture="SeacoParaformer"):
    (directory / "configuration.json").write_text(
        json.dumps(
            {
                "task": "auto-speech-recognition",
                "model": {"type": "funasr"},
            }
        ),
        encoding="utf-8",
    )
    (directory / "config.yaml").write_text(
        f"model: {architecture}\n",
        encoding="utf-8",
    )


def test_finds_nested_funasr_main_model(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    main_model = tmp_path / "paraformer-zh"
    main_model.mkdir()
    _write_funasr_configuration(main_model)

    assert backend.find_main_model(str(tmp_path)) == str(main_model)


def test_load_uses_nested_main_model_and_sibling_auxiliary_models(
    monkeypatch, tmp_path
):
    backend = _load_backend(monkeypatch)
    main_model = tmp_path / "paraformer-zh"
    main_model.mkdir()
    _write_funasr_configuration(main_model)
    for name in ("fsmn-vad", "ct-punc", "cam-plus"):
        (tmp_path / name).mkdir()
    captured = {}

    class FakeAutoModel:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    funasr = types.ModuleType("funasr")
    funasr.AutoModel = FakeAutoModel
    monkeypatch.setitem(sys.modules, "funasr", funasr)

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance.load()

    assert captured["model"] == str(main_model)
    assert captured["model_path"] == str(main_model)
    assert captured["vad_model"] == str(tmp_path / "fsmn-vad")
    assert captured["punc_model"] == str(tmp_path / "ct-punc")
    assert captured["spk_model"] == str(tmp_path / "cam-plus")


def _load_runtime_estimator(monkeypatch):
    vox_box = types.ModuleType("vox_box")
    config = types.ModuleType("vox_box.config.config")
    config.BackendEnum = SimpleNamespace(FUN_ASR="FunASR")
    config.TaskTypeEnum = SimpleNamespace(STT="stt")
    config.Config = object

    downloader = types.ModuleType("vox_box.downloader.downloaders")
    downloader.download_file = lambda **_kwargs: None
    estimator_base = types.ModuleType("vox_box.estimator.base")
    estimator_base.Estimator = object
    model = types.ModuleType("vox_box.utils.model")
    model.create_model_dict = lambda *args, **kwargs: {}

    module_map = {
        "vox_box": vox_box,
        "vox_box.config": types.ModuleType("vox_box.config"),
        "vox_box.config.config": config,
        "vox_box.downloader": types.ModuleType("vox_box.downloader"),
        "vox_box.downloader.downloaders": downloader,
        "vox_box.estimator": types.ModuleType("vox_box.estimator"),
        "vox_box.estimator.base": estimator_base,
        "vox_box.utils": types.ModuleType("vox_box.utils"),
        "vox_box.utils.model": model,
    }
    for name, value in module_map.items():
        monkeypatch.setitem(sys.modules, name, value)

    spec = importlib.util.spec_from_file_location(
        "runtime_funasr_estimator", ESTIMATOR_PATH
    )
    estimator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(estimator)
    return estimator


def test_runtime_estimator_accepts_nested_funasr_pipeline(monkeypatch, tmp_path):
    estimator_module = _load_runtime_estimator(monkeypatch)
    main_model = tmp_path / "paraformer-zh"
    main_model.mkdir()
    _write_funasr_configuration(main_model)

    instance = estimator_module.FunASR(
        SimpleNamespace(
            model=str(tmp_path),
            huggingface_repo_id=None,
            model_scope_model_id=None,
        )
    )

    assert instance._supported() == (True, "SeacoParaformer")


def test_audio_duration_is_not_limited(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    monkeypatch.setattr(
        backend.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(stdout="999999\n"),
    )

    instance = backend.FunASR(
        SimpleNamespace(
            debug=False,
            model=str(tmp_path),
            device="cpu",
            max_audio_duration_seconds=5,
        )
    )

    instance._validate_audio_file(str(tmp_path / "long-audio.mp3"))


def test_load_passes_speaker_model_to_funasr(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    for name in ("fsmn-vad", "ct-punc", "campplus"):
        (tmp_path / name).mkdir()
    captured = {}

    class FakeAutoModel:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    funasr = types.ModuleType("funasr")
    funasr.AutoModel = FakeAutoModel
    monkeypatch.setitem(sys.modules, "funasr", funasr)

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance.load()

    assert captured["vad_model"] == str(tmp_path / "fsmn-vad")
    assert captured["punc_model"] == str(tmp_path / "ct-punc")
    assert captured["spk_model"] == str(tmp_path / "campplus")


def test_load_is_idempotent_and_reports_loaded_state(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    captured = {"loads": 0}

    class FakeAutoModel:
        def __init__(self, **_kwargs):
            captured["loads"] += 1

    funasr = types.ModuleType("funasr")
    funasr.AutoModel = FakeAutoModel
    monkeypatch.setitem(sys.modules, "funasr", funasr)

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _index: instance.load(), range(4)))

    assert instance.is_load() is True
    assert captured["loads"] == 1


def _install_postprocess(monkeypatch):
    postprocess = types.ModuleType("funasr.utils.postprocess_utils")
    postprocess.rich_transcription_postprocess = lambda text: text
    monkeypatch.setitem(sys.modules, "funasr.utils", types.ModuleType("funasr.utils"))
    monkeypatch.setitem(sys.modules, "funasr.utils.postprocess_utils", postprocess)


def test_transcribe_removes_temporary_audio_file(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    audio_path = tmp_path / "funasr-input"

    class FakeTempFile:
        name = str(audio_path)

        def __enter__(self):
            self.file = audio_path.open("wb")
            return self

        def __exit__(self, *_args):
            self.file.close()

        def write(self, content):
            return self.file.write(content)

    monkeypatch.setattr(
        backend.tempfile,
        "NamedTemporaryFile",
        lambda **_kwargs: FakeTempFile(),
    )

    class FakeModel:
        def generate(self, **_kwargs):
            return [{"text": "你好"}]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    assert instance.transcribe(b"audio", temperature=None) == "你好"
    assert not audio_path.exists()


def test_transcribe_removes_temporary_audio_file_when_inference_fails(
    monkeypatch, tmp_path
):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    audio_path = tmp_path / "failed-funasr-input"

    class FakeTempFile:
        name = str(audio_path)

        def __enter__(self):
            self.file = audio_path.open("wb")
            return self

        def __exit__(self, *_args):
            self.file.close()

        def write(self, content):
            return self.file.write(content)

    monkeypatch.setattr(
        backend.tempfile,
        "NamedTemporaryFile",
        lambda **_kwargs: FakeTempFile(),
    )

    class FakeModel:
        def generate(self, **_kwargs):
            raise RuntimeError("decoder failed")

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    with pytest.raises(RuntimeError, match="decoder failed"):
        instance.transcribe(b"audio", temperature=None)
    assert not audio_path.exists()


def test_transcribe_rejects_empty_audio_before_inference(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)

    class FakeModel:
        def generate(self, **_kwargs):
            raise AssertionError("empty audio reached the model")

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    with pytest.raises(ValueError, match="audio.*empty"):
        instance.transcribe(b"", temperature=None)


def test_punctuation_rejects_invalid_utf8_with_actionable_error(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)

    class FakeModel:
        punc_model = object()

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    with pytest.raises(ValueError, match="UTF-8 text"):
        instance.transcribe(b"\xff", language="punctuation", temperature=None)


def test_transcribe_serializes_concurrent_inference_on_one_model(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    state = {"active": 0, "max_active": 0}
    state_lock = threading.Lock()

    class FakeModel:
        def generate(self, **_kwargs):
            with state_lock:
                state["active"] += 1
                state["max_active"] = max(state["max_active"], state["active"])
            time.sleep(0.05)
            with state_lock:
                state["active"] -= 1
            return [{"text": "你好"}]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda _index: instance.transcribe(b"audio", temperature=None),
                range(4),
            )
        )

    assert results == ["你好"] * 4
    assert state["max_active"] == 1


def test_verbose_json_contains_speaker_segments(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    postprocess = types.ModuleType("funasr.utils.postprocess_utils")
    postprocess.rich_transcription_postprocess = lambda text: text
    monkeypatch.setitem(sys.modules, "funasr.utils", types.ModuleType("funasr.utils"))
    monkeypatch.setitem(sys.modules, "funasr.utils.postprocess_utils", postprocess)

    class FakeModel:
        def generate(self, **_kwargs):
            return [
                {
                    "text": "你好",
                    "sentence_info": [
                        {"start": 0, "end": 1200, "sentence": "你好", "spk": 1}
                    ],
                }
            ]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    result = instance.transcribe(
        b"audio",
        response_format="verbose_json",
        return_diagnostics="true",
        temperature=None,
    )

    assert result["text"] == "你好"
    assert result["segments"] == [
        {
            "id": 0,
            "start": 0.0,
            "end": 1.2,
            "text": "你好",
            "raw_text": "你好",
            "speaker": 1,
        }
    ]


def test_verbose_json_can_include_json_safe_embedding_per_sentence(
    monkeypatch, tmp_path
):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)

    class FakeTensor:
        def __init__(self, values):
            self.values = values

        def tolist(self):
            return [self.values]

    class FakeModel:
        spk_model = object()

        def __init__(self):
            self.embedding_index = 0

        def generate(self, **_kwargs):
            return [
                {
                    "text": "会议开始结束",
                    "sentence_info": [
                        {"start": 0, "end": 800, "sentence": "会议开始"},
                        {"start": 800, "end": 1600, "sentence": "结束"},
                    ],
                }
            ]

        def inference(self, *_args, **_kwargs):
            values = ([0.1, 0.2], [0.3, 0.4])[self.embedding_index]
            self.embedding_index += 1
            return [{"spk_embedding": FakeTensor(values)}]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()
    monkeypatch.setattr(
        instance,
        "_read_audio_samples",
        lambda _path: (list(range(32000)), 16000),
    )

    result = instance.transcribe(
        b"audio",
        response_format="verbose_json",
        return_spk_embedding="true",
        temperature=None,
    )

    assert result["segments"][0]["spk_embedding"] == [0.1, 0.2]
    assert result["segments"][1]["spk_embedding"] == [0.3, 0.4]


def test_embedding_extraction_uses_fun_asr_batch_input(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    captured = {}

    class FakeModel:
        spk_model = object()

        def generate(self, **_kwargs):
            return [
                {
                    "text": "会议开始",
                    "sentence_info": [{"start": 0, "end": 800, "sentence": "会议开始"}],
                }
            ]

        def inference(self, audio, **_kwargs):
            captured["audio"] = audio
            # FunASR's CAM++ path receives a batch of audio arrays, even
            # when only one sentence is extracted.
            assert isinstance(audio, list)
            assert len(audio) == 1
            return [{"spk_embedding": [[0.1, 0.2]]}]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()
    monkeypatch.setattr(
        instance,
        "_read_audio_samples",
        lambda _path: (list(range(16000)), 16000),
    )

    result = instance.transcribe(
        b"audio",
        response_format="verbose_json",
        return_spk_embedding="true",
        temperature=None,
    )

    assert len(captured["audio"]) == 1
    assert result["segments"][0]["spk_embedding"] == [0.1, 0.2]


def test_embedding_failure_does_not_fail_transcription(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)

    class FakeModel:
        spk_model = object()

        def generate(self, **_kwargs):
            return [
                {
                    "text": "会议开始",
                    "sentence_info": [{"start": 0, "end": 800, "sentence": "会议开始"}],
                }
            ]

        def inference(self, *_args, **_kwargs):
            raise RuntimeError("speaker model failed")

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()
    monkeypatch.setattr(
        instance,
        "_read_audio_samples",
        lambda _path: (list(range(16000)), 16000),
    )

    result = instance.transcribe(
        b"audio",
        response_format="verbose_json",
        return_spk_embedding="true",
        temperature=None,
    )

    assert result["text"] == "会议开始"
    assert "spk_embedding" not in result["segments"][0]


def test_embedding_extraction_is_opt_in(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    called = {"value": False}

    class FakeModel:
        spk_model = object()

        def generate(self, **_kwargs):
            return [
                {
                    "text": "会议开始",
                    "sentence_info": [{"start": 0, "end": 800, "sentence": "会议开始"}],
                }
            ]

        def inference(self, *_args, **_kwargs):
            called["value"] = True
            return [{"spk_embedding": [0.1, 0.2]}]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()
    monkeypatch.setattr(
        instance,
        "_read_audio_samples",
        lambda _path: (list(range(16000)), 16000),
    )

    result = instance.transcribe(
        b"audio", response_format="verbose_json", temperature=None
    )

    assert result["text"] == "会议开始"
    assert called["value"] is False
    assert "spk_embedding" not in result["segments"][0]


def test_non_wav_audio_is_normalized_before_model_inference(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    calls = []
    normalized_path = tmp_path / "normalized.wav"

    def fake_convert(*args):
        calls.append(args)
        return str(normalized_path)

    monkeypatch.setattr(backend, "convert", fake_convert)

    class FakeModel:
        def generate(self, **_kwargs):
            return [{"text": "你好"}]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    assert (
        instance.transcribe(
            b"audio",
            content_type="audio/mpeg",
            temperature=None,
        )
        == "你好"
    )
    assert calls and calls[0][1:] == ("wav", 1, "mp3")


def test_transcribe_passes_native_timestamp_and_hotword_options(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    captured = {}

    class FakeModel:
        punc_model = object()

        def generate(self, **kwargs):
            captured.update(kwargs)
            return [{"text": "GPU 20", "raw_text": "GPU 20"}]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    result = instance.transcribe(
        b"audio",
        language="en",
        hotword="GPU 20",
        postprocess_hotwords="显卡=>GPU",
        response_format="verbose_json",
        enhance="true",
        enable_dedup="true",
        return_diagnostics="true",
        temperature=None,
    )

    assert result["text"] == "GPU 20"
    assert captured["hotword"] == "GPU 20"
    assert "postprocess_hotwords" not in captured
    assert captured["sentence_timestamp"] is True
    assert captured["output_timestamp"] is True
    assert captured["return_time_stamps"] is True
    assert captured["return_raw_text"] is True
    assert "enhance" not in captured
    assert "enable_dedup" not in captured
    assert "return_diagnostics" not in captured


def test_transcribe_does_not_request_sentence_timestamps_without_punc_model(
    monkeypatch, tmp_path
):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    captured = {}

    class FakeModel:
        punc_model = None

        def generate(self, **kwargs):
            captured.update(kwargs)
            if kwargs.get("sentence_timestamp"):
                raise UnboundLocalError(
                    "local variable 'punc_res' referenced before assignment"
                )
            return [
                {
                    "text": "你好",
                    "raw_text": "你好",
                    "timestamp": [[0, 500]],
                }
            ]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    result = instance.transcribe(
        b"audio", response_format="verbose_json", temperature=None
    )

    assert result["text"] == "你好"
    assert "sentence_timestamp" not in captured
    assert captured["output_timestamp"] is True
    assert captured["return_time_stamps"] is True


def test_verbose_json_preserves_raw_text_and_top_level_timestamps(
    monkeypatch, tmp_path
):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)

    class FakeModel:
        def generate(self, **_kwargs):
            return [
                {
                    "text": "hello world",
                    "raw_text": "hello world",
                    "timestamp": [[0, 400], [400, 900]],
                }
            ]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    result = instance.transcribe(
        b"audio", response_format="verbose_json", temperature=None
    )

    assert result["raw_text"] == "hello world"
    assert result["segments"] == [
        {
            "id": 0,
            "start": 0.0,
            "end": 0.9,
            "text": "hello world",
            "raw_text": "hello world",
            "timestamp": [[0, 400], [400, 900]],
        }
    ]


def test_timestamp_overlap_segments_are_deduplicated(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)

    class FakeModel:
        def generate(self, **_kwargs):
            return [
                {
                    "text": "我们介绍目标产品目标产品提供服务",
                    "raw_text": "我们介绍目标产品目标产品提供服务",
                    "sentence_info": [
                        {"start": 0, "end": 800, "sentence": "我们介绍目标产品"},
                        {"start": 600, "end": 1400, "sentence": "目标产品提供服务"},
                    ],
                }
            ]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    result = instance.transcribe(
        b"audio",
        response_format="verbose_json",
        return_diagnostics="true",
        temperature=None,
    )

    assert result["text"] == "我们介绍目标产品提供服务"
    assert result["diagnostics"]["removed_duplicate_count"] == 1


def test_enhance_false_returns_original_text_without_invoking_enhancer(
    monkeypatch, tmp_path
):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    called = {"value": False}

    def fail_if_called(*_args, **_kwargs):
        called["value"] = True
        raise AssertionError("enhancer should be bypassed")

    monkeypatch.setattr(backend, "enhance_transcription", fail_if_called)

    class FakeModel:
        def generate(self, **_kwargs):
            return [
                {
                    "text": "目标产品目标产品提供服务",
                    "sentence_info": [
                        {"start": 0, "end": 800, "sentence": "目标产品"},
                        {"start": 600, "end": 1400, "sentence": "目标产品提供服务"},
                    ],
                }
            ]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    result = instance.transcribe(
        b"audio",
        response_format="verbose_json",
        enhance="false",
        temperature=None,
    )

    assert called["value"] is False
    assert result["text"] == "目标产品目标产品提供服务"
    assert "diagnostics" not in result


def test_generation_exception_removes_source_and_converted_files(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    source_path = tmp_path / "source.webm"
    converted_path = tmp_path / "converted.wav"

    class FakeTempFile:
        name = str(source_path)

        def __enter__(self):
            self.file = source_path.open("wb")
            return self

        def __exit__(self, *_args):
            self.file.close()

        def write(self, content):
            return self.file.write(content)

    monkeypatch.setattr(
        backend.tempfile,
        "NamedTemporaryFile",
        lambda **_kwargs: FakeTempFile(),
    )
    converted_path.write_bytes(b"converted")
    monkeypatch.setattr(backend, "convert", lambda *_args: str(converted_path))

    class FakeModel:
        def generate(self, **_kwargs):
            raise RuntimeError("decoder failed")

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    with pytest.raises(RuntimeError, match="decoder failed"):
        instance.transcribe(b"audio", content_type="audio/webm", temperature=None)
    assert not source_path.exists()
    assert not converted_path.exists()


def test_invalid_audio_is_rejected_before_model_inference(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    calls = {"generate": 0}

    class FakeProbeError(Exception):
        pass

    def fake_probe(*_args, **_kwargs):
        raise FakeProbeError("invalid data")

    monkeypatch.setattr(backend.subprocess, "run", fake_probe)

    class FakeModel:
        def generate(self, **_kwargs):
            calls["generate"] += 1
            raise AssertionError("invalid audio reached the model")

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    with pytest.raises(ValueError, match="valid audio"):
        instance.transcribe(b"not-audio", content_type="audio/wav", temperature=None)
    assert calls["generate"] == 0


def test_audio_duration_limit_is_not_enforced_before_model_inference(
    monkeypatch, tmp_path
):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    calls = {"generate": 0}

    monkeypatch.setattr(
        backend.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(stdout="6\n"),
    )

    class FakeModel:
        def generate(self, **_kwargs):
            calls["generate"] += 1
            return [{"text": "你好"}]

    instance = backend.FunASR(
        SimpleNamespace(
            debug=False,
            model=str(tmp_path),
            device="cpu",
            max_audio_duration_seconds=5,
        )
    )
    instance._model = FakeModel()

    assert (
        instance.transcribe(b"audio", content_type="audio/wav", temperature=None)
        == "你好"
    )
    assert calls["generate"] == 1


def test_vad_operation_returns_segments_in_seconds(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    postprocess = types.ModuleType("funasr.utils.postprocess_utils")
    postprocess.rich_transcription_postprocess = lambda text: text
    monkeypatch.setitem(sys.modules, "funasr.utils", types.ModuleType("funasr.utils"))
    monkeypatch.setitem(sys.modules, "funasr.utils.postprocess_utils", postprocess)

    class FakeModel:
        vad_model = object()
        vad_kwargs = {"max_end_sil": 800}

        def inference(self, input_file, model, kwargs, disable_pbar):
            assert input_file
            assert model is self.vad_model
            assert kwargs == {"max_end_sil": 800}
            assert disable_pbar is True
            return [{"value": [[430, 2210], [2250, 4535]]}]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    result = instance.transcribe(b"audio", language="vad", temperature=None)

    assert result == {
        "segments": [
            {"start": 0.43, "end": 2.21},
            {"start": 2.25, "end": 4.535},
        ]
    }


def test_punctuation_operation_returns_text(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    postprocess = types.ModuleType("funasr.utils.postprocess_utils")
    postprocess.rich_transcription_postprocess = lambda text: text
    monkeypatch.setitem(sys.modules, "funasr.utils", types.ModuleType("funasr.utils"))
    monkeypatch.setitem(sys.modules, "funasr.utils.postprocess_utils", postprocess)

    class FakeModel:
        punc_model = object()
        punc_kwargs = {"disable_update": True}

        def inference(self, text, model, kwargs, disable_pbar):
            assert text == "你好世界"
            assert model is self.punc_model
            assert kwargs == {"disable_update": True}
            assert disable_pbar is True
            return [{"text": "你好，世界。"}]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    result = instance.transcribe(
        "你好世界".encode("utf-8"), language="punctuation", temperature=None
    )

    assert result == {"text": "你好，世界。"}


def test_diarization_operation_returns_speakers(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    postprocess = types.ModuleType("funasr.utils.postprocess_utils")
    postprocess.rich_transcription_postprocess = lambda text: text
    monkeypatch.setitem(sys.modules, "funasr.utils", types.ModuleType("funasr.utils"))
    monkeypatch.setitem(sys.modules, "funasr.utils.postprocess_utils", postprocess)

    class FakeModel:
        spk_model = object()

        def generate(self, **kwargs):
            assert kwargs["language"] == "auto"
            return [
                {
                    "sentence_info": [
                        {"start": 0, "end": 800, "sentence": "你好", "spk": 1},
                        {"start": 800, "end": 1600, "sentence": "世界", "spk": 2},
                    ]
                }
            ]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()

    result = instance.transcribe(b"audio", language="diarization", temperature=None)

    assert result == {
        "segments": [
            {"id": 0, "start": 0.0, "end": 0.8, "text": "你好", "speaker": 1},
            {"id": 1, "start": 0.8, "end": 1.6, "text": "世界", "speaker": 2},
        ],
        "speakers": [1, 2],
    }


def test_corrections_keep_the_original_audio_text_and_segments(monkeypatch, tmp_path):
    backend = _load_backend(monkeypatch)
    _install_postprocess(monkeypatch)
    text = "显卡和显卡厂 GPU."

    class FakeModel:
        punc_model = object()

        def generate(self, **kwargs):
            assert "postprocess_hotwords" not in kwargs
            return [
                {
                    "text": text,
                    "raw_text": text,
                    "sentence_info": [
                        {"text": text, "start": 100, "end": 2100, "spk": 0}
                    ],
                }
            ]

    instance = backend.FunASR(
        SimpleNamespace(debug=False, model=str(tmp_path), device="cpu")
    )
    instance._model = FakeModel()
    result = instance.transcribe(
        b"audio",
        temperature=None,
        response_format="verbose_json",
        postprocess_hotwords="显卡=>GPU\n显卡厂=>范特科技\nGPU.=>词元",
        enhance=False,
    )
    assert result["text"] == "GPU和范特科技 词元"
    assert result["raw_text"] == text
    assert result["segments"][0]["text"] == result["text"]
    assert result["segments"][0]["speaker"] == 0


@pytest.mark.parametrize(
    "value", ["terms.txt", "https://example.invalid", "/tmp/terms", "a" * 8193]
)
def test_hotwords_are_inline_text_only(monkeypatch, value):
    backend = _load_backend(monkeypatch)
    with pytest.raises(backend.InvalidAudioError):
        backend._inline_hotwords(value)


def test_prevent_cascading_hotword_corrections(monkeypatch):
    backend = _load_backend(monkeypatch)
    with pytest.raises(backend.InvalidAudioError):
        backend._hotword_rules("=>empty")
    item = {"text": "雪 冰"}
    backend._apply_hotwords(item, backend._hotword_rules("雪=>冰\n冰=>水"))
    assert item["text"] == "冰 水"
