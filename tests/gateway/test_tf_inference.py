"""Native inference policy checks. No HTTP, database or inference calls."""

from copy import deepcopy

import pytest

from tokenflash.api.exceptions import BadRequestException
from tokenflash.gateway import policies


def _rule(name, **config):
    return {name: {"enabled": True, "config": config}}


_MASK = _rule("pii_mask", email=True, phone=True)
_BLOCK = _rule("keyword_block", words=["blocked"])
_INPUT = _rule("input_limit", characters=5)


def _receipt(endpoint, payload):
    if endpoint == "responses":
        return {
            "input": [
                {"type": "function_call_output", "call_id": "a", "output": payload}
            ]
        }
    return {
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "a", "content": payload}
                ],
            }
        ]
    }


@pytest.mark.parametrize("endpoint", ["responses", "messages"])
@pytest.mark.parametrize("blocks", [False, True])
def test_policies_cover_tool_result_strings_and_content_arrays(endpoint, blocks):
    def message(value):
        if blocks:
            kind = "input_text" if endpoint == "responses" else "text"
            value = [{"type": kind, "text": value}]
        return _receipt(endpoint, value)

    body = message("mail@example.org 13800000000")
    assert policies.apply_request(_MASK, endpoint, body) is None
    assert body == message("[EMAIL] [PHONE]")
    denied = policies.apply_request(_BLOCK, endpoint, message("BLOCKED"))
    assert denied == "keyword_block"
    body = message("1234")
    body["instructions" if endpoint == "responses" else "system"] = "ab"
    assert policies.apply_request(_INPUT, endpoint, body) == "input_limit"


def test_preserve_arguments_result_ids_and_non_text_media():
    body = {
        "model": "mail@example.org",
        "tools": [{"description": "mail@example.org"}],
        "input": [
            {"type": "function_call", "arguments": "mail@example.org"},
            {
                "type": "function_call_output",
                "call_id": "mail@example.org",
                "output": [
                    {"type": "input_image", "image_url": "https://mail@example.org"},
                    {"type": "input_text", "text": "mail@example.org"},
                ],
            },
        ],
    }
    expected = deepcopy(body)
    expected["input"][1]["output"][1]["text"] = "[EMAIL]"
    assert policies.apply_request(_MASK, "responses", body) is None
    assert body == expected


def test_reject_before_transforming_earlier_fields():
    body = _receipt("messages", [{"type": "text", "text": "blocked"}])
    body["system"] = "mail@example.org"
    original = deepcopy(body)
    denied = policies.apply_request({**_MASK, **_BLOCK}, "messages", body)
    assert denied == "keyword_block"
    assert body == original


@pytest.mark.parametrize(
    "endpoint", ["chat/completions", "completions", "responses", "messages"]
)
@pytest.mark.parametrize("payload", [None, [], "not a JSON object"])
def test_reject_non_object_on_protected_text_endpoints(endpoint, payload):
    with pytest.raises(BadRequestException):
        policies.apply_request(_MASK, endpoint, payload)
    with pytest.raises(BadRequestException):
        policies.apply_request(_rule("output_limit", tokens=100), endpoint, payload)
    with pytest.raises(BadRequestException):
        policies.apply_request(_rule("temperature", maximum=1.0), endpoint, payload)


def test_keep_unprotected_and_non_text_endpoints_unchanged():
    for rules in (
        {},
        _rule("mcp_read_only"),
        {"input_limit": {"enabled": False, "config": {"characters": 1}}},
    ):
        assert policies.apply_request(rules, "chat/completions", None) is None
    for endpoint in ("audio/transcriptions", "images/edits", "embeddings"):
        assert policies.apply_request(_MASK, endpoint, None) is None


def test_reject_excessive_depth_width_and_text_before_mutation(monkeypatch):
    monkeypatch.setattr(policies, "_MAX_CONTENT_ITEMS", 32)
    monkeypatch.setattr(policies, "_MAX_INSPECTED_CHARS", 128)
    nested = "mail@example.org"
    for _ in range(12):
        nested = [{"type": "tool_result", "content": nested}]
    for payload in [nested, ["ok"] * 33, "x" * 129]:
        body = _receipt("messages", payload)
        body["instructions"] = "mail@example.org"
        with pytest.raises(BadRequestException):
            policies.apply_request(_MASK, "messages", body)
        assert body["instructions"] == "mail@example.org"


def test_temperature_policy_enforces_omitted_null_and_invalid_values():
    rule = _rule("temperature", maximum=0.3)

    omitted = {"messages": [{"role": "user", "content": "hi"}]}
    assert policies.apply_request(rule, "chat/completions", omitted) is None
    assert omitted["temperature"] == 0.3

    null_val = {"messages": [{"role": "user", "content": "hi"}], "temperature": None}
    assert policies.apply_request(rule, "chat/completions", null_val) is None
    assert null_val["temperature"] == 0.3

    clamped = {"messages": [{"role": "user", "content": "hi"}], "temperature": 1.2}
    assert policies.apply_request(rule, "chat/completions", clamped) is None
    assert clamped["temperature"] == 0.3

    kept = {"messages": [{"role": "user", "content": "hi"}], "temperature": 0.1}
    assert policies.apply_request(rule, "chat/completions", kept) is None
    assert kept["temperature"] == 0.1

    for bad in (True, False, -0.1, 2.5, float("nan"), float("inf"), "0.2"):
        body = {"messages": [{"role": "user", "content": "hi"}], "temperature": bad}
        with pytest.raises(BadRequestException):
            policies.apply_request(rule, "chat/completions", body)
