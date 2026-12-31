import json
import logging
import math
import os
import re
import subprocess
import tempfile
import threading
import wave
from typing import Dict, List, Optional

try:
    from .asr_enhancer import (
        enhance_transcription,
        _valid_interval,
        _valid_timestamp_pairs,
    )
except (ImportError, ValueError):
    from asr_enhancer import (
        enhance_transcription,
        _valid_interval,
        _valid_timestamp_pairs,
    )

from vox_box.backends.stt.base import STTBackend
from vox_box.config.config import BackendEnum, Config, TaskTypeEnum
from vox_box.utils.audio import convert
from vox_box.utils.log import log_method
from vox_box.utils.model import create_model_dict

try:
    from vox_box.server.transcription_params import InvalidAudioError
except ImportError:

    class InvalidAudioError(ValueError):
        """Raised when uploaded audio cannot be decoded or validated."""


logger = logging.getLogger(__name__)


def _hotword_rules(value):
    """Compile literal, non-cascading corrections for the display transcript."""
    if not value:
        return {}
    if not isinstance(value, str) or len(value) > 8192:
        raise InvalidAudioError("Expected a short list of hotword corrections")
    rules = {}
    for line in value.splitlines():
        if not line.strip():
            continue
        source, sep, target = line.partition("=>")
        source, target = source.strip(), target.strip()
        if not sep or not source or not target or max(len(source), len(target)) > 128:
            raise InvalidAudioError("Use one source=>target hotword pair per line")
        rules[source] = target
    if len(rules) > 128:
        raise InvalidAudioError("A maximum of 128 hotword pairs is supported")
    return rules


def _apply_hotwords(transcript, rules):
    if not rules:
        return
    words = sorted(rules, key=len, reverse=True)
    pattern = re.compile("|".join(map(re.escape, words)))
    for item in [transcript, *transcript.get("segments", [])]:
        if isinstance(item.get("text"), str):
            item["text"] = pattern.sub(lambda m: rules[m[0]], item["text"])


def _inline_hotwords(value):
    # FunASR can also read a URL or a file. Only accept user-supplied plain text.
    if not isinstance(value, str) or len(value) > 8192:
        raise InvalidAudioError("Expected a short list of inline hotwords")
    text = value.strip()
    if (
        text.lower().startswith("http")
        or text.lower().endswith(".txt")
        or "/" in text
        or "\\" in text
        or "\x00" in text
    ):
        raise InvalidAudioError("Only inline hotwords are supported")
    return text


def _parse_bool(value, default):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _audio_format_hint(content_type):
    if not content_type:
        return None
    content_type = content_type.split(";", 1)[0].strip().lower()
    return {
        "audio/mpeg": "mp3",
        "audio/x-mpeg": "mp3",
        "audio/mp3": "mp3",
        "audio/mpga": "mp3",
        "audio/mp4": "m4a",
        "audio/m4a": "m4a",
        "audio/x-m4a": "m4a",
        "audio/aac": "aac",
        "audio/x-aac": "aac",
        "audio/wma": "wma",
        "audio/x-ms-wma": "wma",
        "audio/x-ms-wax": "wma",
        "audio/opus": "opus",
        "audio/x-opus+ogg": "opus",
        "audio/ogg": "ogg",
        "audio/x-ogg": "ogg",
        "audio/flac": "flac",
        "audio/x-flac": "flac",
        "audio/wav": "wav",
        "audio/x-wav": "wav",
        "audio/wave": "wav",
        "audio/webm": "webm",
        "video/webm": "webm",
    }.get(content_type)


def _is_funasr_asr_model(directory):
    configuration_path = os.path.join(directory, "configuration.json")
    if not os.path.isfile(configuration_path):
        return False
    try:
        with open(configuration_path, "r", encoding="utf-8") as f:
            configuration = json.load(f)
    except (OSError, json.JSONDecodeError):
        return False
    return (
        configuration.get("task") == "auto-speech-recognition"
        and configuration.get("model", {}).get("type") == "funasr"
    )


def find_main_model(directory):
    """Find the ASR model inside a directory-backed FunASR pipeline.

    Registry packages may contain the ASR model and optional VAD, punctuation,
    and speaker models as sibling directories.  Vox-box receives the common
    parent directory, while FunASR must receive the ASR directory itself.
    """
    if _is_funasr_asr_model(directory):
        return directory
    try:
        subdirs = sorted(
            name
            for name in os.listdir(directory)
            if os.path.isdir(os.path.join(directory, name))
        )
    except OSError:
        return directory
    for subdir in subdirs:
        candidate = os.path.join(directory, subdir)
        if _is_funasr_asr_model(candidate):
            return candidate
    return directory


def find_auxiliary_models(directory):
    """Find optional FunASR models bundled beside the main ASR model.

    FunASR's official pipeline accepts VAD, punctuation, and speaker models
    as separate local directories.  Model packages use descriptive names
    such as ``fsmn-vad``, ``ct-punc``, and ``campplus``; normalize those names
    here so the package layout does not depend on a particular upstream name.
    """
    model_dirs = {"vad": None, "punc": None, "spk": None}
    subdirs = sorted(
        name
        for name in os.listdir(directory)
        if os.path.isdir(os.path.join(directory, name))
    )

    for subdir in subdirs:
        normalized = subdir.lower().replace("_", "-")
        path = os.path.join(directory, subdir)
        if model_dirs["vad"] is None and "vad" in normalized:
            model_dirs["vad"] = path
        elif model_dirs["punc"] is None and "punc" in normalized:
            model_dirs["punc"] = path
        elif model_dirs["spk"] is None and any(
            marker in normalized for marker in ("spk", "campplus", "cam++", "cam-plus")
        ):
            model_dirs["spk"] = path

    return model_dirs


def check_subdirectories(directory):
    models = find_auxiliary_models(directory)
    if not any(models.values()):
        parent = os.path.dirname(os.path.abspath(directory))
        if parent != os.path.abspath(directory):
            models = find_auxiliary_models(parent)
    return models["vad"], models["punc"], models["spk"]


class FunASR(STTBackend):
    def __init__(
        self,
        cfg: Config,
    ):
        self.model_load = False
        self._cfg = cfg
        self._model = None
        self._model_dict = {}
        self._inference_lock = threading.Lock()
        self._log_level = "INFO"
        if self._cfg.debug:
            self._log_level = "DEBUG"

        self._main_model = find_main_model(self._cfg.model)
        self._configuration_json = None
        self._config_json = None
        configuration_path = os.path.join(self._main_model, "configuration.json")
        config_json_path = os.path.join(self._main_model, "config.json")
        if os.path.exists(configuration_path):
            with open(configuration_path, "r", encoding="utf-8") as f:
                self._configuration_json = json.load(f)

        if os.path.exists(config_json_path):
            with open(config_json_path, "r", encoding="utf-8") as f:
                self._config_json = json.load(f)

    def load(self):
        from funasr import AutoModel

        with self._inference_lock:
            if self.model_load:
                return self
            return self._load_once(AutoModel)

    def _load_once(self, auto_model):
        vad_model, punc_model, spk_model = check_subdirectories(self._cfg.model)
        self._model = auto_model(
            model=self._main_model,
            vad_model=vad_model,
            punc_model=punc_model,
            spk_model=spk_model,
            device=self._cfg.device,
            model_path=self._main_model,
            log_level=self._log_level,
            disable_update=True,
            vad_kwargs={"max_single_segment_time": 60000},
        )

        self._languages = self._get_languages()

        self._model_dict = create_model_dict(
            self._cfg.model,
            task_type=TaskTypeEnum.STT,
            backend_framework=BackendEnum.FUN_ASR,
            languages=self._languages,
        )
        self.model_load = True
        return self

    def is_load(self) -> bool:
        return self.model_load

    def model_info(self) -> Dict:
        return self._model_dict

    @log_method
    def transcribe(
        self,
        audio: bytes,
        language: Optional[str] = None,
        prompt: Optional[str] = None,
        temperature: Optional[float] = 0.2,
        timestamp_granularities: Optional[List[str]] = None,
        response_format: str = "json",
        **kwargs,
    ):
        with self._inference_lock:
            return self._transcribe_once(
                audio,
                language,
                prompt,
                temperature,
                timestamp_granularities,
                response_format,
                **kwargs,
            )

    def _transcribe_once(
        self,
        audio: bytes,
        language: Optional[str] = None,
        prompt: Optional[str] = None,
        temperature: Optional[float] = 0.2,
        timestamp_granularities: Optional[List[str]] = None,
        response_format: str = "json",
        **kwargs,
    ):
        from funasr.utils.postprocess_utils import rich_transcription_postprocess

        if not audio:
            raise ValueError("Input audio must not be empty")

        language = "auto" if language is None else language

        if timestamp_granularities is not None:
            logger.warning(
                "Param `timestamp_granularities` is not supported for FunASR"
            )

        if language == "vad":
            return self._detect_voice_activity(audio, kwargs)
        if language == "punctuation":
            return self._restore_punctuation(audio, rich_transcription_postprocess)
        if language == "diarization":
            return self._diarize_audio(audio, kwargs, rich_transcription_postprocess)

        if prompt is not None or temperature is not None:
            # https://arxiv.org/abs/2402.08846?spm=a2c6h.13066369.question.5.34f0ef7e3Rad2n&file=2402.08846
            # https://github.com/modelscope/FunASR/issues/1523
            # https://github.com/modelscope/FunASR/blob/main/examples/industrial_data_pretraining/qwen_audio/demo_chat.py#L6
            logger.info("Only FunASR LLM transcription supports prompt and temperature")

        source_file = self._write_audio_file(audio)
        input_file = source_file
        converted_file = None
        try:
            converted_file = self._normalize_audio_file(
                input_file, kwargs.get("content_type")
            )
            if converted_file:
                input_file = converted_file

            self._validate_audio_file(input_file)
            controls = self._extract_enhancer_controls(kwargs)
            rules = _hotword_rules(kwargs.get("postprocess_hotwords"))
            generate_kwargs = {}
            if kwargs.get("hotword"):
                generate_kwargs["hotword"] = _inline_hotwords(kwargs["hotword"])
            generate_kwargs.update(
                {
                    "input": input_file,
                    "language": language,
                    "prompt": prompt,
                    "temperature": temperature,
                    "use_itn": True,
                    "log_level": self._log_level,
                    "output_timestamp": True,
                    "return_time_stamps": True,
                    "return_raw_text": True,
                }
            )
            # FunASR 1.1.x references an uninitialized ``punc_res`` when
            # sentence timestamps are requested without a punctuation model
            # (for example, SenseVoice). Keep word timestamps enabled, but
            # let the backend build a single fallback segment from them.
            if getattr(self._model, "punc_model", None) is not None:
                generate_kwargs["sentence_timestamp"] = True

            res = self._generate_with_timestamp_fallback(generate_kwargs)
            result = res[0] if res else {}
            if not isinstance(result, dict):
                result = {"text": result}

            enhanced, enhanced_ok = self._enhance_result(
                result, rich_transcription_postprocess, controls
            )
            _apply_hotwords(enhanced, rules)
            if controls["return_spk_embedding"] and response_format == "verbose_json":
                self._attach_speaker_embeddings(enhanced["segments"], input_file)

            if response_format != "verbose_json":
                return enhanced["text"]

            response = {
                "text": enhanced["text"],
                "raw_text": enhanced["raw_text"],
                "segments": enhanced["segments"],
                "enhanced": enhanced_ok,
            }
            if controls["return_diagnostics"]:
                response["diagnostics"] = enhanced["diagnostics"]
            return response
        finally:
            self._remove_temporary_files(source_file, converted_file)

    def _enhance_result(self, result, postprocess, controls):
        if controls["enhance"]:
            try:
                return (
                    enhance_transcription(
                        result, postprocess, enable_dedup=controls["enable_dedup"]
                    ),
                    True,
                )
            except Exception:
                logger.exception("FunASR ASR enhancement failed")
        return {
            "text": postprocess(result.get("text", "")),
            "raw_text": result.get("raw_text", result.get("text", "")),
            "segments": self._format_segments(result, postprocess),
            "diagnostics": {
                "enabled": controls["enhance"] and controls["enable_dedup"],
                "removed_duplicate_count": 0,
                "removed_duplicates": [],
            },
        }, False

    @staticmethod
    def _extract_enhancer_controls(kwargs: Dict) -> Dict[str, bool]:
        return {
            "enhance": _parse_bool(kwargs.get("enhance"), True),
            "enable_dedup": _parse_bool(kwargs.get("enable_dedup"), True),
            "return_diagnostics": _parse_bool(kwargs.get("return_diagnostics"), False),
            "return_spk_embedding": _parse_bool(
                kwargs.get("return_spk_embedding"), False
            ),
        }

    @staticmethod
    def _normalize_audio_file(input_file: str, content_type: Optional[str]):
        try:
            return convert(input_file, "wav", 1, _audio_format_hint(content_type))
        except Exception as exc:
            raise InvalidAudioError(
                "Input audio is not a valid audio container or could not be read"
            ) from exc

    @staticmethod
    def _json_safe_embedding(value):
        if value is None:
            return None
        if hasattr(value, "tolist"):
            value = value.tolist()
        while (
            isinstance(value, list) and len(value) == 1 and isinstance(value[0], list)
        ):
            value = value[0]
        if not isinstance(value, (list, tuple)) or not value:
            return None
        embedding = []
        for item in value:
            try:
                number = float(item)
            except (TypeError, ValueError):
                return None
            if not math.isfinite(number):
                return None
            embedding.append(number)
        return embedding or None

    @staticmethod
    def _read_audio_samples(input_file):
        """Read normalized PCM audio for per-sentence speaker extraction."""
        import numpy as np

        with wave.open(input_file, "rb") as wav_file:
            sample_rate = wav_file.getframerate()
            channels = wav_file.getnchannels()
            sample_width = wav_file.getsampwidth()
            frames = wav_file.readframes(wav_file.getnframes())
        if sample_width != 2:
            raise ValueError("Speaker embedding extraction requires 16-bit PCM audio")
        samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32)
        if channels > 1:
            samples = samples.reshape(-1, channels).mean(axis=1)
        return samples / 32768.0, sample_rate

    def _extract_speaker_embedding(self, segment_audio):
        spk_model = getattr(self._model, "spk_model", None)
        if spk_model is None:
            return None
        if hasattr(self._model, "inference"):
            # FunASR's internal inference API expects a batch of audio
            # samples.  Passing the one-dimensional segment directly makes
            # it interpret every sample as a separate item (or fail inside
            # the CAM++ frontend), so keep the single segment batched.
            result = self._model.inference(
                [segment_audio],
                model=spk_model,
                kwargs=getattr(self._model, "spk_kwargs", {}) or {},
                disable_pbar=True,
            )
        elif hasattr(spk_model, "generate"):
            result = spk_model.generate(input=segment_audio)
        else:
            return None
        first = result[0] if isinstance(result, (list, tuple)) and result else result
        if not isinstance(first, dict):
            return None
        return self._json_safe_embedding(first.get("spk_embedding"))

    def _attach_speaker_embeddings(self, segments, input_file):
        if not segments or getattr(self._model, "spk_model", None) is None:
            return
        try:
            samples, sample_rate = self._read_audio_samples(input_file)
        except Exception:
            logger.exception("Unable to read audio for speaker embeddings")
            return
        for segment in segments:
            try:
                start_ms = float(segment["start"]) * 1000
                end_ms = float(segment["end"]) * 1000
                start_sample = max(int(start_ms * sample_rate / 1000), 0)
                end_sample = min(int(end_ms * sample_rate / 1000), len(samples))
                if end_sample <= start_sample:
                    continue
                embedding = self._extract_speaker_embedding(
                    samples[start_sample:end_sample]
                )
                if embedding is not None:
                    segment["spk_embedding"] = embedding
            except Exception:
                logger.exception("Speaker embedding extraction failed for segment")

    def _generate_with_timestamp_fallback(self, generate_kwargs: Dict):
        try:
            return self._model.generate(**generate_kwargs)
        except TypeError as exc:
            message = str(exc).lower()
            if (
                "unexpected keyword" not in message
                and "keyword argument" not in message
            ):
                raise
            optional_keys = {
                "sentence_timestamp",
                "output_timestamp",
                "return_time_stamps",
                "return_raw_text",
            }
            if not optional_keys.intersection(generate_kwargs):
                raise
            logger.warning(
                "FunASR model does not support native timestamp options; "
                "retrying without them: %s",
                exc,
            )
            fallback_kwargs = {
                key: value
                for key, value in generate_kwargs.items()
                if key not in optional_keys
            }
            return self._model.generate(**fallback_kwargs)

    def _validate_audio_file(self, input_file: str):
        try:
            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    input_file,
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except Exception as exc:
            raise InvalidAudioError(
                "Input audio is not a valid audio container or could not be read"
            ) from exc

        try:
            duration = float((probe.stdout or "").strip())
        except (TypeError, ValueError) as exc:
            raise ValueError("Input audio has no valid duration") from exc
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Input audio duration must be positive and finite")

    def _detect_voice_activity(self, audio: bytes, kwargs: Dict):
        vad_model = getattr(self._model, "vad_model", None)
        if vad_model is None:
            raise ValueError(
                "The selected FunASR model does not include an FSMN-VAD component"
            )

        source_file = self._write_audio_file(audio)
        input_file = source_file
        converted_file = None
        try:
            converted_file = self._normalize_audio_file(
                input_file, kwargs.get("content_type")
            )
            if converted_file:
                input_file = converted_file

            self._validate_audio_file(input_file)
            try:
                result = self._model.inference(
                    input_file,
                    model=vad_model,
                    kwargs=getattr(self._model, "vad_kwargs", {}) or {},
                    disable_pbar=True,
                )
            except Exception:
                logger.exception("FunASR FSMN-VAD inference failed")
                raise
            values = result[0].get("value", []) if result else []
            segments = []
            for value in values or []:
                if isinstance(value, dict):
                    start = value.get("start", value.get("begin"))
                    end = value.get("end", value.get("stop"))
                elif isinstance(value, (list, tuple)) and len(value) >= 2:
                    start, end = value[0], value[1]
                else:
                    continue
                if start is None or end is None:
                    continue
                segments.append(
                    {"start": float(start) / 1000, "end": float(end) / 1000}
                )
            return {"segments": segments}
        finally:
            self._remove_temporary_files(source_file, converted_file)

    def _restore_punctuation(self, audio: bytes, postprocess):
        punc_model = getattr(self._model, "punc_model", None)
        if punc_model is None:
            raise ValueError(
                "The selected FunASR model does not include a CT-PUNC component"
            )

        try:
            text = audio.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("Punctuation input must be valid UTF-8 text") from exc
        if not text.strip():
            raise ValueError("Punctuation input must not be empty")
        try:
            result = self._model.inference(
                text,
                model=punc_model,
                kwargs=getattr(self._model, "punc_kwargs", {}) or {},
                disable_pbar=True,
            )
        except Exception:
            logger.exception("FunASR CT-PUNC inference failed")
            raise
        punctuated_text = result[0].get("text", "") if result else ""
        return {"text": postprocess(punctuated_text)}

    def _diarize_audio(self, audio: bytes, kwargs: Dict, postprocess):
        spk_model = getattr(self._model, "spk_model", None)
        if spk_model is None:
            raise ValueError(
                "The selected FunASR model does not include a CAM++ speaker component"
            )

        source_file = self._write_audio_file(audio)
        input_file = source_file
        converted_file = None
        try:
            converted_file = self._normalize_audio_file(
                input_file, kwargs.get("content_type")
            )
            if converted_file:
                input_file = converted_file

            self._validate_audio_file(input_file)
            try:
                result = self._model.generate(
                    input=input_file,
                    language="auto",
                    prompt=None,
                    temperature=None,
                    use_itn=True,
                    log_level=self._log_level,
                )
            except Exception:
                logger.exception("FunASR CAM++ diarization inference failed")
                raise
            result = result[0] if result else {}
            segments = self._format_segments(result, postprocess, include_details=False)
            speakers = []
            for segment in segments:
                speaker = segment.get("speaker")
                if speaker is not None and speaker not in speakers:
                    speakers.append(speaker)
            speakers.sort(key=str)
            return {"segments": segments, "speakers": speakers}
        finally:
            self._remove_temporary_files(source_file, converted_file)

    @staticmethod
    def _format_segments(result: Dict, postprocess, *, include_details=True):
        sentence_info = result.get("sentence_info") or []
        if not sentence_info and result.get("timestamp") is not None:
            sentence_info = [
                {
                    "text": result.get("text", ""),
                    "raw_text": result.get("raw_text", result.get("text", "")),
                    "timestamp": result.get("timestamp"),
                }
            ]
        segments = []
        for index, segment in enumerate(sentence_info):
            if not isinstance(segment, dict):
                continue
            timestamp_pairs = _valid_timestamp_pairs(
                segment.get("timestamp", segment.get("time_stamp"))
            )
            interval = _valid_interval(segment.get("start"), segment.get("end"))
            if not interval and timestamp_pairs:
                interval = timestamp_pairs[0][0], timestamp_pairs[-1][1]
            segment_text = segment.get("sentence", segment.get("text", ""))
            if isinstance(segment_text, list):
                segment_text = "".join(segment_text)
            item = {
                "id": index,
                "text": postprocess(segment_text),
            }
            if include_details:
                item["raw_text"] = segment.get("raw_text", segment_text)
            if interval:
                item["start"] = interval[0] / 1000
                item["end"] = interval[1] / 1000
            if include_details and timestamp_pairs:
                item["timestamp"] = timestamp_pairs
            if "spk" in segment:
                item["speaker"] = segment["spk"]
            segments.append(item)
        return segments

    @staticmethod
    def _write_audio_file(audio: bytes):
        with tempfile.NamedTemporaryFile(buffering=0, delete=False) as f:
            f.write(audio)
            return f.name

    @staticmethod
    def _remove_temporary_files(input_file: str, converted_file: Optional[str]):
        for path in {input_file, converted_file}:
            if not path:
                continue
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass

    def _get_languages(self) -> List[Dict]:
        return [
            {"auto": "auto"},
        ]
