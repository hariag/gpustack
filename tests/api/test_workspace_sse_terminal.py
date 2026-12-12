"""Pure, collectable SSE receipt fixtures; no worker, DB, client or ledger."""

import hashlib
import json
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timezone
from uuid import UUID

from unittest import TestCase

from gpustack.api.workspace_inference import CanonicalRoute, WorkspaceInferenceDecision
from gpustack.api.workspace_sse_terminal import (
    ObservedWorkerStream,
    StreamProfile,
    StreamSource,
    validate_workspace_stream_terminal,
)
from gpustack.api.workspace_target_lookup import CanonicalLocalTarget
from gpustack.api.workspace_terminal_receipt import (
    PilotAttempt,
    PilotTerminalStatus as S,
    WorkerTokenUsage,
)
from gpustack.api.workspace_worker_binding import VettedPilotTarget
from gpustack.schemas.model_usage import OperationEnum

PROFILE = StreamProfile.OPENAI_CHAT_FINAL_USAGE_V1
NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
DECISION = WorkspaceInferenceDecision(
    7, 10, CanonicalRoute(101, 20), OperationEnum.CHAT_COMPLETION, None
)
TARGET = VettedPilotTarget(
    CanonicalLocalTarget(DECISION, 303, 202), 71, 61, 62, 60, NOW, NOW
)
ATTEMPT = PilotAttempt(UUID(int=1), UUID(int=2), TARGET, "pilot-exact")
BASE = {
    "id": "fixture-chunk",
    "object": "chat.completion.chunk",
    "model": "pilot-exact",
}
USAGE = {
    "prompt_tokens": 8,
    "completion_tokens": 2,
    "total_tokens": 10,
    "prompt_tokens_details": {"cached_tokens": 3},
}


def chunk(delta, reason=None, **extra):
    return {
        **BASE,
        "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
        "usage": None,
        **extra,
    }


def frame(obj):
    return b"data: " + json.dumps(obj, ensure_ascii=False).encode() + b"\n\n"


ROLE = frame(chunk({"role": "assistant", "content": ""}))
TEXT = frame(chunk({"content": "你好，fixture"}))
END = frame(chunk({"content": "!"}, "stop"))
TOTAL = frame({**BASE, "choices": [], "usage": USAGE})
DONE = b"data: [DONE]\n\n"
GOOD = ROLE + TEXT + END + TOTAL + DONE
REPLY = ObservedWorkerStream(
    ATTEMPT.attempt_id,
    TARGET,
    StreamSource.RAW_BOUND_DIRECT_WORKER,
    True,
    200,
    "text/event-stream; charset=utf-8",
    (GOOD,),
)


def observe(wire=None, *, reply=REPLY, attempt=ATTEMPT, enabled=True, profile=PROFILE):
    if wire is not None:
        reply = replace(reply, chunks=(wire,))
    return validate_workspace_stream_terminal(
        attempt, reply, enabled=enabled, profile=profile
    )


def rejects(result, expected=None):
    assert result.receipt is None
    if expected is not None:
        assert result.status is expected
    else:
        assert result.status is not S.WORKER_COMPLETED


def test_default_gate_and_profile():
    for enabled, profile in (
        (False, PROFILE),
        (1, PROFILE),
        (True, None),
        (True, PROFILE.value),
    ):
        rejects(observe(enabled=enabled, profile=profile), S.DISABLED)


def test_valid_utf8_split_crlf_heartbeat_and_raw_digest():
    wire = (ROLE + b": keep-alive\n\n" + TEXT + END + TOTAL + DONE).replace(
        b"\n", b"\r\n"
    )
    # Each byte split verifies both UTF-8 and CRLF may cross segment boundaries.
    reply = replace(REPLY, chunks=tuple(bytes((x,)) for x in wire))
    out = observe(reply=reply)
    assert out.status is S.WORKER_COMPLETED
    receipt = out.receipt
    assert (
        receipt.target is TARGET and receipt.target.active_target.decision is DECISION
    )
    assert receipt.target.active_target.decision.consumer_principal_id == 10
    assert receipt.target.active_target.decision.route.owner_principal_id == 20
    assert (
        receipt.profile is PROFILE
        and receipt.source is StreamSource.RAW_BOUND_DIRECT_WORKER
    )
    assert receipt.usage == WorkerTokenUsage(8, 2, 10, 3)
    assert receipt.response_sha256 == hashlib.sha256(wire).hexdigest()
    assert not hasattr(receipt, "text") and not hasattr(receipt, "client_delivered")
    with TestCase().assertRaises(FrozenInstanceError):
        receipt.final_reason = "length"


def test_explicit_length_and_optional_cache_stay_raw():
    length = frame(chunk({}, "length"))
    usage = {k: v for k, v in USAGE.items() if k != "prompt_tokens_details"}
    result = observe(
        ROLE + TEXT + length + frame({**BASE, "choices": [], "usage": usage}) + DONE
    )
    assert result.receipt.final_reason == "length"
    assert result.receipt.usage.cached_input_tokens is None


BINDING_CASES = [
    (replace(REPLY, attempt_id=UUID(int=8)), S.UNCORRELATED),
    (replace(REPLY, target=replace(TARGET, model_instance_id=77)), S.UNCORRELATED),
    (replace(REPLY, source="raw_bound_direct_worker"), S.UNCORRELATED),
    (replace(REPLY, complete_transport=False), S.TRANSPORT_INCOMPLETE),
    (replace(REPLY, complete_transport=1), S.TRANSPORT_INCOMPLETE),
    (replace(REPLY, status=206), S.UPSTREAM_FAILURE),
    (replace(REPLY, status=500), S.UPSTREAM_FAILURE),
    (replace(REPLY, content_type="application/json"), S.INVALID_TERMINAL),
    (replace(REPLY, chunks=(b"x",) * 4097), S.INVALID_TERMINAL),
    (replace(REPLY, chunks=(b"x" * (256 * 1024 + 1),)), S.INVALID_TERMINAL),
    (replace(REPLY, chunks=(b"", GOOD)), S.INVALID_TERMINAL),
]


def test_out_of_band_binding_and_transport():
    for reply, expected in BINDING_CASES:
        rejects(observe(reply=reply), expected)


INVALID_WIRES = [
    DONE,
    ROLE + TEXT + END + DONE,
    ROLE + TEXT + TOTAL + DONE,
    ROLE + TEXT + END + TOTAL,
    GOOD[:-1],
    GOOD + DONE,
    GOOD + b": late keep-alive\n\n",
    GOOD + b"data: \n\n",
    ROLE + TEXT + END + END + TOTAL + DONE,
    ROLE + TEXT + END + TOTAL + TOTAL + DONE,
    ROLE + TEXT + END + TOTAL + TEXT + DONE,
    ROLE + TEXT + END + TOTAL + frame({"error": "simulated"}) + DONE,
    ROLE
    + TEXT
    + END
    + frame({**BASE, "choices": [], "usage": {**USAGE, "total_tokens": 11}})
    + DONE,
    ROLE
    + TEXT
    + END
    + frame(
        {
            **BASE,
            "choices": [],
            "usage": {**USAGE, "prompt_tokens_details": {"cached_tokens": 9}},
        }
    )
    + DONE,
    ROLE + frame(chunk({"content": "look"}, usage=USAGE)) + END + TOTAL + DONE,
    ROLE + frame(chunk({"content": "look"}, id="different")) + END + TOTAL + DONE,
    ROLE + frame(chunk({"content": "look"}, model="wrong")) + END + TOTAL + DONE,
    ROLE
    + frame(
        chunk({"content": "look"}, choices=[{"index": 1, "delta": {"content": "text"}}])
    )
    + END
    + TOTAL
    + DONE,
    ROLE
    + frame(
        chunk(
            {"content": "look"},
            choices=[{"index": 0, "delta": {}}, {"index": 1, "delta": {}}],
        )
    )
    + END
    + TOTAL
    + DONE,
    ROLE
    + frame(chunk({"reasoning": "not the text profile"}))
    + TEXT
    + END
    + TOTAL
    + DONE,
    ROLE + TEXT + frame(chunk({}, "tool_calls")) + TOTAL + DONE,
    ROLE + ROLE + TEXT + END + TOTAL + DONE,
    TEXT + END + TOTAL + DONE,
    ROLE + frame(chunk({}, "stop")) + TOTAL + DONE,
    ROLE
    + TEXT
    + END
    + TOTAL.replace(b'"usage": {', b'"usage": null, "usage": {')
    + DONE,
    ROLE
    + TEXT
    + END
    + TOTAL.replace(b'"total_tokens": 10', b'"total_tokens": NaN')
    + DONE,
    ROLE + b"event: error\ndata: {}\n\n",
    ROLE + b"data: {}\ndata: {}\n\n",
    ROLE + b"data: \xff\n\n" + TEXT + END + TOTAL + DONE,
    ROLE + b"data: " + b"x" * (16 * 1024) + b"\n\n",
    b": x\n\n" * 2049 + GOOD,
    GOOD.replace(b"\n", b"\r"),
]


def test_missing_conflicting_replayed_or_partial_stream_never_receipts():
    for wire in INVALID_WIRES:
        rejects(observe(wire))


def test_repeated_validation_is_not_durable_deduplication():
    first = observe()
    assert observe() == first
    later = replace(ATTEMPT, attempt_id=UUID(int=3))
    second = observe(attempt=later, reply=replace(REPLY, attempt_id=later.attempt_id))
    assert second.receipt.operation_key == first.receipt.operation_key
    assert second.receipt.attempt_id != first.receipt.attempt_id
    assert not hasattr(second.receipt, "billable")


if __name__ == "__main__":
    test_default_gate_and_profile()
    test_valid_utf8_split_crlf_heartbeat_and_raw_digest()
    test_explicit_length_and_optional_cache_stay_raw()
    test_out_of_band_binding_and_transport()
    test_missing_conflicting_replayed_or_partial_stream_never_receipts()
    test_repeated_validation_is_not_durable_deduplication()
    print(f"{4 + len(BINDING_CASES) + len(INVALID_WIRES)} SSE terminal cases passed")
