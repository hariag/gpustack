"""Deterministic post-processing for FunASR transcription results.

The enhancer deliberately does not use a language model.  It only removes text
that is strongly explained by overlapping ASR segments or by an obvious
three-copy decoding loop.  The original model output is retained as
``raw_text`` so callers can audit every change.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any, Callable, Mapping, Sequence
import unicodedata

_TOKEN_RE = re.compile(
    r"[A-Za-z]+(?:['’][A-Za-z]+)?|[0-9]+(?:[.,:/%+-][0-9]+)*|"
    r"[\u3400-\u4dbf\u4e00-\u9fff]|[^\w\s]",
    re.UNICODE,
)


@dataclass(frozen=True)
class TimestampToken:
    text: str
    start_ms: int | None
    end_ms: int | None
    segment_id: int


@dataclass(frozen=True)
class _TextToken:
    text: str
    normalized: str
    start: int
    end: int


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "".join(str(item) for item in value)
    return str(value)


def normalize_comparison_text(text: str) -> str:
    """Normalize text used for equality checks without changing output text."""

    normalized = unicodedata.normalize("NFKC", _as_text(text)).casefold()
    return "".join(char for char in normalized if char.isalnum())


def _text_tokens(text: str) -> list[_TextToken]:
    tokens = []
    for match in _TOKEN_RE.finditer(_as_text(text)):
        raw = match.group(0)
        normalized = normalize_comparison_text(raw)
        if not normalized:
            continue
        tokens.append(
            _TextToken(
                text=raw,
                normalized=normalized,
                start=match.start(),
                end=match.end(),
            )
        )
    return tokens


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _valid_interval(start: Any, end: Any) -> tuple[float, float] | None:
    start_number = _number(start)
    end_number = _number(end)
    if start_number is None or end_number is None:
        return None
    if start_number < 0 or end_number <= start_number:
        return None
    return start_number, end_number


def _normal_number(value: float) -> int | float:
    return int(value) if value.is_integer() else value


def _valid_timestamp_pairs(value: Any) -> list[list[int | float]]:
    if not isinstance(value, (list, tuple)):
        return []
    pairs = []
    for item in value:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        interval = _valid_interval(item[0], item[1])
        if interval is None:
            continue
        pairs.append([_normal_number(interval[0]), _normal_number(interval[1])])
    return pairs


def _timestamp_value(value: Mapping[str, Any]) -> Any:
    if "timestamp" in value:
        return value.get("timestamp")
    return value.get("time_stamp")


def _longest_suffix_prefix(
    previous_text: str, current_text: str
) -> tuple[int, int] | None:
    previous_tokens = _text_tokens(previous_text)
    current_tokens = _text_tokens(current_text)
    max_length = min(len(previous_tokens), len(current_tokens))
    for length in range(max_length, 0, -1):
        previous_suffix = [token.normalized for token in previous_tokens[-length:]]
        current_prefix = [token.normalized for token in current_tokens[:length]]
        if previous_suffix == current_prefix:
            return length, current_tokens[length - 1].end
    return None


def _remove_prefix(text: str, cutoff: int) -> tuple[str, str]:
    source = _as_text(text)
    return source[cutoff:], source[:cutoff]


def _segment_interval(
    segment: Mapping[str, Any], timestamp_pairs: Sequence[Sequence[int | float]]
) -> tuple[float, float] | None:
    interval = _valid_interval(segment.get("start"), segment.get("end"))
    if interval is not None:
        return interval
    if timestamp_pairs:
        return float(timestamp_pairs[0][0]), float(timestamp_pairs[-1][1])
    return None


def _build_timestamp_tokens(
    text: str,
    timestamp_pairs: Sequence[Sequence[int | float]],
    segment_id: int,
) -> list[TimestampToken]:
    text_tokens = _text_tokens(text)
    if not timestamp_pairs:
        return [
            TimestampToken(token.text, None, None, segment_id) for token in text_tokens
        ]
    if len(text_tokens) == len(timestamp_pairs):
        return [
            TimestampToken(
                token.text,
                int(pair[0]) if float(pair[0]).is_integer() else int(pair[0]),
                int(pair[1]) if float(pair[1]).is_integer() else int(pair[1]),
                segment_id,
            )
            for token, pair in zip(text_tokens, timestamp_pairs)
        ]
    return [
        TimestampToken(
            text,
            int(timestamp_pairs[0][0]),
            int(timestamp_pairs[-1][1]),
            segment_id,
        )
    ]


def _make_segment(
    segment: Mapping[str, Any],
    segment_id: int,
    postprocess: Callable[[str], str],
    *,
    fallback_text: str = "",
) -> dict[str, Any]:
    raw_text = _as_text(
        segment.get(
            "raw_text",
            segment.get("sentence", segment.get("text", fallback_text)),
        )
    )
    source_text = _as_text(segment.get("sentence", segment.get("text", fallback_text)))
    processed_text = _as_text(postprocess(source_text))
    timestamp_pairs = _valid_timestamp_pairs(_timestamp_value(segment))
    interval = _segment_interval(segment, timestamp_pairs)
    timestamp_tokens = _build_timestamp_tokens(source_text, timestamp_pairs, segment_id)
    output = {"id": segment_id, "text": processed_text, "raw_text": raw_text}
    if interval is not None:
        output["start"] = interval[0] / 1000
        output["end"] = interval[1] / 1000
    if timestamp_pairs:
        output["timestamp"] = timestamp_pairs
    if "spk" in segment:
        output["speaker"] = segment["spk"]
    output["_start_ms"] = interval[0] if interval is not None else None
    output["_end_ms"] = interval[1] if interval is not None else None
    output["_has_explicit_timing"] = any(
        key in segment for key in ("start", "end", "timestamp", "time_stamp")
    )
    output["_timestamp_tokens"] = timestamp_tokens
    return output


def _segments_from_result(
    result: Mapping[str, Any], postprocess: Callable[[str], str]
) -> list[dict[str, Any]]:
    sentence_info = result.get("sentence_info")
    if isinstance(sentence_info, (list, tuple)) and sentence_info:
        segments = []
        for index, segment in enumerate(sentence_info):
            if isinstance(segment, Mapping):
                segments.append(_make_segment(segment, index, postprocess))
        return segments

    text = _as_text(result.get("text", ""))
    timestamp_value = result.get("timestamp", result.get("time_stamp"))
    if timestamp_value is not None:
        return [
            _make_segment(
                {
                    "text": text,
                    "raw_text": result.get("raw_text", text),
                    "timestamp": timestamp_value,
                },
                0,
                postprocess,
            )
        ]
    return []


def _public_segment(segment: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in segment.items() if not key.startswith("_")}


def _remove_repeated_ngrams(
    text: str, segment_id: int
) -> tuple[str, list[dict[str, Any]]]:
    source = _as_text(text)
    deletions = []
    while True:
        tokens = _text_tokens(source)
        found = None
        max_ngram = min(8, len(tokens) // 3)
        for ngram_length in range(max_ngram, 0, -1):
            for start in range(0, len(tokens) - ngram_length * 3 + 1):
                unit = [
                    token.normalized for token in tokens[start : start + ngram_length]
                ]
                repeats = 1
                while (
                    start + (repeats + 1) * ngram_length <= len(tokens)
                    and [
                        token.normalized
                        for token in tokens[
                            start
                            + repeats * ngram_length : start
                            + (repeats + 1) * ngram_length
                        ]
                    ]
                    == unit
                ):
                    repeats += 1
                if repeats >= 3:
                    remove_start = tokens[start + ngram_length].start
                    remove_end = tokens[start + repeats * ngram_length - 1].end
                    found = (remove_start, remove_end, source[remove_start:remove_end])
                    break
            if found is not None:
                break
        if found is None:
            break
        remove_start, remove_end, removed_text = found
        source = source[:remove_start] + source[remove_end:]
        deletions.append(
            {
                "reason": "repeated_ngram",
                "segment_id": segment_id,
                "removed_text": removed_text,
            }
        )
    return source, deletions


def enhance_transcription(
    result: Mapping[str, Any],
    postprocess: Callable[[str], str],
    *,
    enable_dedup: bool = True,
) -> dict[str, Any]:
    """Return an auditable, deterministically de-duplicated transcription."""

    raw_text = _as_text(result.get("raw_text", result.get("text", "")))
    segments = _segments_from_result(result, postprocess)
    diagnostics = {
        "enabled": bool(enable_dedup),
        "removed_duplicate_count": 0,
        "removed_duplicates": [],
    }

    if not enable_dedup:
        if segments:
            text = "".join(segment["text"] for segment in segments)
        else:
            text = _as_text(postprocess(_as_text(result.get("text", ""))))
        return {
            "text": text,
            "raw_text": raw_text,
            "segments": [_public_segment(segment) for segment in segments],
            "diagnostics": diagnostics,
        }

    for index in range(1, len(segments)):
        previous = segments[index - 1]
        current = segments[index]
        previous_start = previous.get("_start_ms")
        previous_end = previous.get("_end_ms")
        current_start = current.get("_start_ms")
        current_end = current.get("_end_ms")
        timestamp_overlap = (
            previous_start is not None
            and previous_end is not None
            and current_start is not None
            and current_end is not None
            and max(previous_start, current_start) < min(previous_end, current_end)
        )
        match = _longest_suffix_prefix(previous["text"], current["text"])
        if match is None:
            continue
        match_length, cutoff = match
        if not timestamp_overlap:
            if previous["_has_explicit_timing"] or current["_has_explicit_timing"]:
                continue
            current_token_count = len(_text_tokens(current["text"]))
            if match_length >= current_token_count:
                continue
        current["text"], removed_text = _remove_prefix(current["text"], cutoff)
        if removed_text:
            deletion = {
                "reason": "timestamp_overlap" if timestamp_overlap else "suffix_prefix",
                "segment_id": current["id"],
                "removed_text": removed_text,
            }
            diagnostics["removed_duplicates"].append(deletion)

    if segments:
        for segment in segments:
            segment["text"], deletions = _remove_repeated_ngrams(
                segment["text"], segment["id"]
            )
            diagnostics["removed_duplicates"].extend(deletions)
        text = "".join(segment["text"] for segment in segments)
    else:
        text, deletions = _remove_repeated_ngrams(
            _as_text(postprocess(_as_text(result.get("text", "")))), 0
        )
        diagnostics["removed_duplicates"].extend(deletions)

    diagnostics["removed_duplicate_count"] = len(diagnostics["removed_duplicates"])
    return {
        "text": text,
        "raw_text": raw_text,
        "segments": [_public_segment(segment) for segment in segments],
        "diagnostics": diagnostics,
    }
