"""Native ingress latency: one HTTP observation, never one per engine hop."""

import json
from typing import Optional

from prometheus_client import Summary

from gpustack.utils.name import metric_name

NATIVE_E2E = metric_name("native_ingress_e2e_seconds")
NATIVE_TTFT = metric_name("native_ingress_ttft_seconds")

_E2E = Summary(
    NATIVE_E2E, "Completed native inference duration, in seconds", ["model_id"]
)
_TTFT = Summary(
    NATIVE_TTFT, "Native streaming time to first output, in seconds", ["model_id"]
)


def has_output_token(payload: bytes) -> bool:
    """An SSE role announcement, keepalive or usage chunk is not a token."""
    for line in payload.splitlines():
        if not line.startswith(b"data:"):
            continue
        try:
            event = json.loads(line[5:].strip())
        except (ValueError, UnicodeDecodeError):
            continue
        if not isinstance(event, dict):
            continue
        for choice in event.get("choices") or ():
            if not isinstance(choice, dict):
                continue
            delta = choice.get("delta")
            if choice.get("text") or (
                isinstance(delta, dict)
                and any(
                    delta.get(k) for k in ("content", "reasoning_content", "tool_calls")
                )
            ):
                return True
    return False


def observe(model_id: int, elapsed: float, ttft: Optional[float]) -> None:
    if type(model_id) is not int or model_id <= 0:
        return
    _E2E.labels(model_id=str(model_id)).observe(elapsed)
    if ttft is not None:
        _TTFT.labels(model_id=str(model_id)).observe(ttft)
