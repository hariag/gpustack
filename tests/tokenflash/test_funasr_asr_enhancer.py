import importlib.util
import sys
from pathlib import Path

ENHANCER_PATH = (
    Path(__file__).resolve().parents[2]
    / "pack"
    / "tokenflash"
    / "funasr"
    / "asr_enhancer.py"
)


def _load_enhancer():
    spec = importlib.util.spec_from_file_location("funasr_asr_enhancer", ENHANCER_PATH)
    enhancer = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = enhancer
    spec.loader.exec_module(enhancer)
    return enhancer


def test_removes_chinese_timestamp_overlap_and_reports_reason():
    enhancer = _load_enhancer()

    enhanced = enhancer.enhance_transcription(
        result={
            "text": "我们介绍目标产品目标产品提供服务",
            "raw_text": "我们介绍目标产品目标产品提供服务",
            "sentence_info": [
                {"start": 0, "end": 800, "sentence": "我们介绍目标产品"},
                {"start": 600, "end": 1400, "sentence": "目标产品提供服务"},
            ],
        },
        postprocess=lambda value: value,
        enable_dedup=True,
    )

    assert enhanced["text"] == "我们介绍目标产品提供服务"
    assert enhanced["diagnostics"]["removed_duplicate_count"] == 1
    deletion = enhanced["diagnostics"]["removed_duplicates"][0]
    assert deletion["reason"] == "timestamp_overlap"
    assert deletion["segment_id"] == 1
    assert deletion["removed_text"] == "目标产品"


def test_removes_case_insensitive_english_word_overlap_preserving_first_casing():
    enhancer = _load_enhancer()

    enhanced = enhancer.enhance_transcription(
        result={
            "text": "We use GPU GPU for inference",
            "sentence_info": [
                {"start": 0, "end": 1000, "sentence": "We use GPU"},
                {"start": 900, "end": 1800, "sentence": "gpu for inference"},
            ],
        },
        postprocess=lambda value: value,
    )

    assert enhanced["text"] == "We use GPU for inference"
    assert enhanced["diagnostics"]["removed_duplicates"][0]["removed_text"] == "gpu"


def test_removes_punctuation_only_difference_at_timestamp_overlap():
    enhancer = _load_enhancer()

    enhanced = enhancer.enhance_transcription(
        result={
            "text": "你好，世界，世界。",
            "sentence_info": [
                {"start": 0, "end": 900, "sentence": "你好，世界"},
                {"start": 800, "end": 1500, "sentence": "，世界。"},
            ],
        },
        postprocess=lambda value: value,
    )

    assert enhanced["text"] == "你好，世界。"


def test_uses_longest_suffix_prefix_fallback_without_timestamps():
    enhancer = _load_enhancer()

    enhanced = enhancer.enhance_transcription(
        result={
            "text": "我们介绍目标产品目标产品提供服务",
            "sentence_info": [
                {"sentence": "我们介绍目标产品"},
                {"sentence": "目标产品提供服务"},
            ],
        },
        postprocess=lambda value: value,
    )

    assert enhanced["text"] == "我们介绍目标产品提供服务"
    assert enhanced["diagnostics"]["removed_duplicates"][0]["reason"] == (
        "suffix_prefix"
    )


def test_preserves_repeated_sentence_when_timestamps_do_not_overlap():
    enhancer = _load_enhancer()
    text = "这是重要信息这是重要信息"

    enhanced = enhancer.enhance_transcription(
        result={
            "text": text,
            "sentence_info": [
                {"start": 0, "end": 500, "sentence": "这是重要信息"},
                {"start": 500, "end": 1000, "sentence": "这是重要信息"},
            ],
        },
        postprocess=lambda value: value,
    )

    assert enhanced["text"] == text
    assert enhanced["diagnostics"]["removed_duplicate_count"] == 0


def test_reduces_three_copy_ngram_but_preserves_two_copy_natural_phrases():
    enhancer = _load_enhancer()

    repeated = enhancer.enhance_transcription(
        result={"text": "这个系统可以实时翻译实时翻译实时翻译。"},
        postprocess=lambda value: value,
    )
    chinese_natural = enhancer.enhance_transcription(
        result={"text": "非常非常重要"},
        postprocess=lambda value: value,
    )
    english_natural = enhancer.enhance_transcription(
        result={"text": "very very good"},
        postprocess=lambda value: value,
    )

    assert repeated["text"] == "这个系统可以实时翻译。"
    assert repeated["diagnostics"]["removed_duplicates"][0]["reason"] == (
        "repeated_ngram"
    )
    assert chinese_natural["text"] == "非常非常重要"
    assert english_natural["text"] == "very very good"


def test_ignores_invalid_timestamp_intervals_without_losing_text():
    enhancer = _load_enhancer()

    enhanced = enhancer.enhance_transcription(
        result={
            "text": "坏时间仍然保留",
            "sentence_info": [
                {"start": -1, "end": 100, "sentence": "坏时间"},
                {"start": 300, "end": 200, "sentence": "仍然保留"},
            ],
        },
        postprocess=lambda value: value,
    )

    assert enhanced["text"] == "坏时间仍然保留"
    assert all(
        "start" not in segment and "end" not in segment
        for segment in enhanced["segments"]
    )


def test_disable_dedup_preserves_original_text_and_segment_text():
    enhancer = _load_enhancer()
    result = {
        "text": "目标产品目标产品提供服务",
        "sentence_info": [
            {"start": 0, "end": 800, "sentence": "目标产品"},
            {"start": 600, "end": 1400, "sentence": "目标产品提供服务"},
        ],
    }

    enhanced = enhancer.enhance_transcription(
        result=result,
        postprocess=lambda value: value,
        enable_dedup=False,
    )

    assert enhanced["text"] == result["text"]
    assert [segment["text"] for segment in enhanced["segments"]] == [
        "目标产品",
        "目标产品提供服务",
    ]
    assert enhanced["diagnostics"]["removed_duplicate_count"] == 0


def test_converts_segment_bounds_to_seconds_and_preserves_token_milliseconds():
    enhancer = _load_enhancer()

    enhanced = enhancer.enhance_transcription(
        result={
            "text": "你好世界",
            "sentence_info": [
                {
                    "start": 0,
                    "end": 900,
                    "sentence": "你好世界",
                    "timestamp": [[0, 300], [300, 900]],
                }
            ],
        },
        postprocess=lambda value: value,
    )

    assert enhanced["segments"] == [
        {
            "id": 0,
            "start": 0.0,
            "end": 0.9,
            "text": "你好世界",
            "raw_text": "你好世界",
            "timestamp": [[0, 300], [300, 900]],
        }
    ]


def test_maps_top_level_timestamp_to_a_bounded_segment():
    enhancer = _load_enhancer()

    enhanced = enhancer.enhance_transcription(
        result={
            "text": "hello world",
            "raw_text": "hello world",
            "timestamp": [[0, 400], [400, 900]],
        },
        postprocess=lambda value: value.upper(),
    )

    assert enhanced["text"] == "HELLO WORLD"
    assert enhanced["raw_text"] == "hello world"
    assert enhanced["segments"] == [
        {
            "id": 0,
            "start": 0.0,
            "end": 0.9,
            "text": "HELLO WORLD",
            "raw_text": "hello world",
            "timestamp": [[0, 400], [400, 900]],
        }
    ]
