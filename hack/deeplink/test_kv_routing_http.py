"""HTTP fixtures using the pinned DLRouter two-hop executor, not real GPUs."""

import asyncio
from contextlib import ExitStack
from unittest.mock import patch

from fastapi.testclient import TestClient
from http_fixture import engine
from kv_residency import KVScope, PrefillKVResidency
from kv_routing import CanonicalPrompt, PrefillRouting
from router import create_app

SCOPE = KVScope("authorized-tenant", "m@fixed", "renderer@fixed", "server-scope-salt")
PROMPT = {"model": "m", "prompt": "synthetic text"}
IDS = (10, 11, 20, 21, 30)
PATH = "/v1/completions"


def warm_feed():
    index = PrefillKVResidency(SCOPE, block_size=2)
    index.begin("p-warm")
    assert index.apply(
        "p-warm",
        0,
        [
            1.0,
            [
                {
                    "type": "BlockStored",
                    "block_hashes": [11, 22],
                    "parent_block_hash": None,
                    "token_ids": list(IDS[:4]),
                    "block_size": 2,
                    "medium": "GPU",
                    "group_idx": 0,
                    "extra_keys": [[SCOPE.cache_salt], None],
                }
            ],
            0,
        ],
    )
    return index


async def render(path, payload):
    assert path == PATH
    assert payload["cache_salt"] == SCOPE.cache_salt
    return CanonicalPrompt(SCOPE.renderer_fingerprint, IDS)


def test_prefill_only_affinity_and_default_rr_are_distinct():
    with ExitStack() as stack:
        p1, calls1, _ = stack.enter_context(engine("P"))
        p2, calls2, _ = stack.enter_context(engine("P"))
        d1, dcalls1, _ = stack.enter_context(engine("D"))
        d2, dcalls2, _ = stack.enter_context(engine("D"))
        conf = {"prefill": [p1, p2], "decode": [d1, d2]}
        with TestClient(create_app("m", **conf)) as client:
            for _ in range(4):
                assert client.post(PATH, json=PROMPT).json() == {"id": "D"}
        assert [len(c) for c in (calls1, calls2, dcalls1, dcalls2)] == [2, 2, 2, 2]
        assert all("cache_salt" not in body for body, _ in calls1 + calls2)
        for calls in (calls1, calls2, dcalls1, dcalls2):
            calls.clear()

        policy = PrefillRouting(SCOPE, render, {p2: warm_feed()})
        with TestClient(create_app("m", **conf, prefill_routing=policy)) as client:
            for _ in range(3):
                assert client.post(PATH, json=PROMPT).json() == {"id": "D"}
            sse = client.post(PATH, json={**PROMPT, "stream": True})
            assert sse.content.endswith(b"[DONE]\n\n")
        assert [len(c) for c in (calls1, calls2, dcalls1, dcalls2)] == [0, 4, 2, 2]
        assert all(body["cache_salt"] == SCOPE.cache_salt for body, _ in calls2)
        assert all(
            body["kv_transfer_params"]["remote_block_ids"] == [1]
            for body, _ in dcalls1 + dcalls2
        )


def test_missing_invalid_stale_or_unsupported_hints_fall_back():
    calls = []

    async def renderer(path, payload):
        calls.append(payload)
        if payload["prompt"] == "no evidence":
            return None
        if payload["prompt"] == "wrong renderer":
            return CanonicalPrompt("wrong", IDS)
        return await render(path, payload)

    with ExitStack() as stack:
        p1, calls1, _ = stack.enter_context(engine("P"))
        p2, calls2, _ = stack.enter_context(engine("P"))
        d, _, _ = stack.enter_context(engine("D"))
        with patch("kv_residency.monotonic", return_value=10):
            policy = PrefillRouting(SCOPE, renderer, {p2: warm_feed()})
        with TestClient(
            create_app("m", prefill=[p1, p2], decode=[d], prefill_routing=policy)
        ) as client:
            for prompt in ("no evidence", "wrong renderer"):
                assert (
                    client.post(PATH, json={**PROMPT, "prompt": prompt}).status_code
                    == 200
                )
            assert (
                client.post(PATH, json={**PROMPT, "cache_salt": "caller"}).status_code
                == 200
            )
            with patch("kv_residency.monotonic", return_value=40):
                assert client.post(PATH, json=PROMPT).status_code == 200
        assert len(calls1) == len(calls2) == 2
        assert len(calls) == 3


def test_timeout_keeps_request_and_cancellation_is_reaped():
    async def run():
        stop = asyncio.Event()
        released = asyncio.Event()

        async def noncooperative(path, payload):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await stop.wait()
                released.set()

        policy = PrefillRouting(
            SCOPE, noncooperative, {}, render_timeout=0.01, max_pending_renders=1
        )
        try:
            request, canonical = await asyncio.wait_for(
                policy.prepare(PATH, PROMPT), 0.2
            )
            assert request is PROMPT and canonical is None
            request, canonical = await policy.prepare(PATH, PROMPT)
            assert request is PROMPT and canonical is None
        finally:
            stop.set()
        await asyncio.wait_for(released.wait(), 0.2)
        await asyncio.sleep(0)
        assert not policy._pending

    asyncio.run(run())


def test_warm_prefill_failure_still_never_dispatches_decode():
    with ExitStack() as stack:
        p1, cold, _ = stack.enter_context(engine("P"))
        p2, warm, state = stack.enter_context(engine("P"))
        d, decode, _ = stack.enter_context(engine("D"))
        state["transfer"] = False
        policy = PrefillRouting(SCOPE, render, {p2: warm_feed()})
        with TestClient(
            create_app("m", prefill=[p1, p2], decode=[d], prefill_routing=policy)
        ) as client:
            assert client.post(PATH, json=PROMPT).status_code == 502
        assert len(warm) == 1 and not cold and not decode
