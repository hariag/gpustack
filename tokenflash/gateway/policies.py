"""Request policies shared by the model proxy, MCP gateway and policy preview."""

import json
import math
import re
import time
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlmodel.ext.asyncio.session import AsyncSession

from tokenflash.api.exceptions import BadRequestException, ConflictException
from sqlalchemy import select

from tokenflash.gateway.service_catalog import PILOTS
from tokenflash.gateway.tool_store import policies as policy_versions
from tokenflash.server.cache import (
    delete_cache_by_key,
    register_cache_clear_hook,
    register_key_invalidation_hook,
)


class StrictPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class WordList(StrictPolicy):
    words: list[str] = Field(default_factory=list, max_length=80)

    @field_validator("words")
    @classmethod
    def clean(cls, terms: list[str]) -> list[str]:
        if any(not term.strip() or len(term) > 128 for term in terms):
            raise ValueError("Expected nonempty terms up to 128 characters")
        return list(dict.fromkeys(term.strip() for term in terms))


class TextBudget(StrictPolicy):
    characters: int = Field(64000, ge=1, le=2_000_000)


class TokenBudget(StrictPolicy):
    tokens: int = Field(4096, ge=1, le=1048576)


class Temperature(StrictPolicy):
    maximum: float = Field(1.0, ge=0, le=2, allow_inf_nan=False)


class PersonalData(StrictPolicy):
    email: bool = True
    phone: bool = True


class ResponseBudget(StrictPolicy):
    kilobytes: int = Field(64, ge=1, le=64)


# Order is part of the policy contract. Reject before transformation.
RULES = {
    "input_limit": TextBudget,
    "keyword_block": WordList,
    "pii_mask": PersonalData,
    "output_limit": TokenBudget,
    "temperature": Temperature,
    "mcp_read_only": StrictPolicy,
    "mcp_tool_block": WordList,
    "mcp_result_limit": ResponseBudget,
}
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w.-]{1,190}\.[A-Za-z]{2,24}\b")
PHONE = re.compile(r"(?<!\d)(?:\+?86[ -]?)?1[3-9]\d{9}(?!\d)")


class PluginUpdate(StrictPolicy):
    enabled: bool
    config: dict
    revision: int = Field(ge=0)


def validate_rule(key: str, enabled: bool, values: dict) -> dict:
    if key not in RULES:
        raise BadRequestException("Unknown gateway plugin")
    try:
        clean = RULES[key].model_validate(values).model_dump()
    except ValidationError:
        raise BadRequestException("Invalid gateway plugin configuration") from None
    if enabled and "words" in clean and not clean["words"]:
        raise BadRequestException("Provide at least one blocked item")
    if enabled and key == "pii_mask" and not any(clean.values()):
        raise BadRequestException("Choose at least one field to mask")
    return clean


_POLICY_CACHE_TTL_SECONDS = 5.0
_POLICY_CACHE_KEY = "gateway_policies"
_policy_cache: Optional[tuple[float, int, dict]] = None


def invalidate_policy_cache() -> None:
    """Clear the process-local gateway policy cache."""
    global _policy_cache
    _policy_cache = None


register_cache_clear_hook(invalidate_policy_cache)
register_key_invalidation_hook(_POLICY_CACHE_KEY, invalidate_policy_cache)


async def broadcast_policy_invalidation() -> None:
    """Clear local policy cache and notify peer replicas via the coordinator."""
    invalidate_policy_cache()
    await delete_cache_by_key(_key=_POLICY_CACHE_KEY)


async def load_policies(
    session: AsyncSession, *, use_cache: bool = False
) -> tuple[int, dict]:
    global _policy_cache
    if use_cache and _policy_cache is not None:
        expires_at, cached_rev, cached_rules = _policy_cache
        if time.monotonic() < expires_at:
            return cached_rev, cached_rules
    row = (
        await session.execute(
            select(policy_versions).order_by(policy_versions.c.revision.desc()).limit(1)
        )
    ).first()
    if row is None:
        result = (0, {})
    else:
        result = (row.revision, row.rules)
    if use_cache:
        _policy_cache = (time.monotonic() + _POLICY_CACHE_TTL_SECONDS, *result)
    return result


def describe(policies: dict) -> list[dict]:
    items = []
    for key, schema in RULES.items():
        defaults = schema().model_dump()
        current = policies.get(key, {})
        items.append(
            dict(
                key=key,
                defaults=defaults,
                tools=(
                    [i["pilot"] for i in PILOTS.values()]
                    if key == "mcp_tool_block"
                    else []
                ),
                config=current.get("config", defaults),
                enabled=current.get("enabled", False),
                revision=current.get("revision", 0),
                updated_at=current.get("updated_at"),
            )
        )
    return items


def next_policy(previous: dict, key: str, change: PluginUpdate, now: str) -> dict:
    clean = validate_rule(key, change.enabled, change.config)
    if previous.get(key, {}).get("revision", 0) != change.revision:
        raise ConflictException("The plugin has changed. Refresh and try again.")
    return {
        **previous,
        key: dict(
            enabled=change.enabled,
            config=clean,
            revision=change.revision + 1,
            updated_at=now,
        ),
    }


def _active(policies: dict, name: str) -> Optional[dict]:
    item = policies.get(name)
    return item["config"] if item and item["enabled"] else None


_TEXT_ENDPOINTS = {"chat/completions", "completions", "responses", "messages"}
_INFERENCE_RULES = (
    "input_limit",
    "keyword_block",
    "pii_mask",
    "output_limit",
    "temperature",
)
_MAX_CONTENT_DEPTH = 8
_MAX_CONTENT_ITEMS = 16_384
_MAX_INSPECTED_CHARS = 2_000_000


def _text_fields(body: dict):
    """Visit text slots only, including tool replies in both wire formats.

    Deliberately skip function arguments, schemas, media sources, IDs and other
    non-content fields. Fail closed on excessive nesting or fan-out instead of
    silently skipping the remaining message blocks.
    """
    remaining = _MAX_CONTENT_ITEMS

    def visit(container, key, depth):
        nonlocal remaining
        remaining -= 1
        if depth > _MAX_CONTENT_DEPTH or remaining < 0:
            raise BadRequestException(
                "Message structure exceeds policy inspection limits",
                is_openai_exception=True,
            )
        value = container[key]
        if isinstance(value, str):
            yield container, key
        elif isinstance(value, list):
            for index in range(len(value)):
                yield from visit(value, index, depth + 1)
        elif isinstance(value, dict):
            if isinstance(value.get("text"), str):
                yield value, "text"
            # Includes both string and block-array Anthropic tool_result content.
            if "content" in value:
                yield from visit(value, "content", depth + 1)
            if value.get("type") == "function_call_output" and "output" in value:
                yield from visit(value, "output", depth + 1)

    for key in ("prompt", "input", "instructions", "messages", "system"):
        if key in body:
            yield from visit(body, key, 0)


def _mask(text: str, config: dict) -> str:
    if config["email"]:
        text = EMAIL.sub("[EMAIL]", text)
    if config["phone"]:
        text = PHONE.sub("[PHONE]", text)
    return text


def _limit_tokens(endpoint: str, body: dict, maximum: int) -> None:
    if endpoint == "responses":
        keys = ["max_output_tokens"]
    else:
        keys = [
            name for name in ("max_tokens", "max_completion_tokens") if name in body
        ] or ["max_tokens"]
    for key in keys:
        value = body.get(key)
        if value is None or (type(value) is int and value > maximum):
            body[key] = maximum
        elif type(value) is not int or value < 1:
            raise BadRequestException("Invalid token limit", is_openai_exception=True)


def apply_request(policies: dict, endpoint: str, body_json: Any) -> Optional[str]:
    """Guard protected text endpoints before forwarding any form or JSON body."""
    if endpoint not in _TEXT_ENDPOINTS or not any(
        _active(policies, key) is not None for key in _INFERENCE_RULES
    ):
        return None
    if not isinstance(body_json, dict):
        raise BadRequestException(
            "Active inference policies require a JSON object",
            is_openai_exception=True,
        )
    return apply_inference(policies, endpoint, body_json)


def apply_inference(policies: dict, endpoint: str, body: dict) -> Optional[str]:
    """Apply policies in place. Return the blocking rule without logging content."""
    if not policies or endpoint not in _TEXT_ENDPOINTS:
        return None
    size = _active(policies, "input_limit")
    words = _active(policies, "keyword_block")
    privacy = _active(policies, "pii_mask")
    fields = []
    if size or words or privacy:
        characters = 0
        for container, key in _text_fields(body):
            characters += len(container[key])
            if size and characters > size["characters"]:
                return "input_limit"
            if characters > _MAX_INSPECTED_CHARS:
                raise BadRequestException(
                    "Input exceeds policy inspection limits", is_openai_exception=True
                )
            fields.append((container, key))
    if words:
        terms = [word.casefold() for word in words["words"]]
        for container, k in fields:
            value = container[k].casefold()
            if any(t in value for t in terms):
                return "keyword_block"
    if privacy:
        for container, k in fields:
            container[k] = _mask(container[k], privacy)
    tokens = _active(policies, "output_limit")
    if tokens:
        _limit_tokens(endpoint, body, tokens["tokens"])
    temp = _active(policies, "temperature")
    if temp:
        val = body.get("temperature")
        if val is None:
            body["temperature"] = temp["maximum"]
        elif (
            type(val) not in (int, float)
            or not math.isfinite(val)
            or val < 0
            or val > 2
        ):
            raise BadRequestException(
                "Invalid temperature value", is_openai_exception=True
            )
        else:
            body["temperature"] = min(val, temp["maximum"])
    return None


def tool_denied(policies: dict, tool: dict) -> Optional[str]:
    if _active(policies, "mcp_read_only") is not None and not tool["readOnly"]:
        return "mcp_read_only"
    block = _active(policies, "mcp_tool_block")
    if block and {
        tool["name"].casefold(),
        tool.get("slug", "").casefold(),
    }.intersection(s.casefold() for s in block["words"]):
        return "mcp_tool_block"
    return None


def result_blocked(policies: dict, result: Any) -> bool:
    rule = _active(policies, "mcp_result_limit")
    if not rule:
        return False
    payload = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
    return len(payload) > rule["kilobytes"] * 1024


def apply_tool_text(policy: dict, text: str, *, output=False) -> str:
    size = _active(policy, "input_limit")
    if not output and size and len(text) > size["characters"]:
        raise ValueError("input_limit")
    disabled = _active(policy, "keyword_block")
    if disabled and any(
        term.casefold() in text.casefold() for term in disabled["words"]
    ):
        raise ValueError("keyword_block")
    privacy = _active(policy, "pii_mask")
    return _mask(text, privacy) if privacy else text


def preview(policy: dict, sample) -> dict:
    body = {
        "messages": [{"content": sample.text}],
        "temperature": sample.temperature,
        "max_tokens": sample.max_tokens,
    }
    blocked = apply_inference(policy, "chat/completions", body)

    hidden = [
        i["name"]
        for i in PILOTS.values()
        if tool_denied(
            policy, {"slug": i["slug"], "name": i["pilot"], "readOnly": True}
        )
    ]
    return {
        "blocked": blocked,
        "text": body["messages"][0]["content"] if not blocked else "",
        "max_tokens": body["max_tokens"],
        "temperature": body["temperature"],
        "hidden": hidden,
        "result_blocked": result_blocked(policy, sample.text),
    }
