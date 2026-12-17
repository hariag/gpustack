"""Fixture-level checks with the real DLRouter and real local HTTP sockets."""

import asyncio
import json
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

import router
from router import _complete_vllm_events, create_app, endpoint


@contextmanager
def engine(role):
    calls = []
    state = {"model": "m", "status": 200, "transfer": True}

    class Handler(BaseHTTPRequestHandler):
        def reply(self, data, content_type="application/json"):
            self.send_response(state["status"])
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.reply(json.dumps({"data": [{"id": state["model"]}]}).encode())

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((data, self.headers.get("X-Request-Id")))
            result = {"id": role}
            if role == "P" and state["transfer"]:
                result["kv_transfer_params"] = {
                    "do_remote_prefill": True,
                    "remote_engine_id": "p1",
                    "remote_block_ids": [1],
                }
            if data.get("stream"):
                self.reply(
                    state.get(
                        "stream_body", b'data: {"id":"stream"}\n\ndata: [DONE]\n\n'
                    ),
                    "text/event-stream",
                )
            else:
                self.reply(json.dumps(result).encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", calls, state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:80",
        "http://worker-name:80",
        "http://127.0.0.1:80@127.0.0.2:80",
        "http://127.0.0.1:0",
        "http://127.0.0.1:80/",
        "http://127.0.0.1:80?",
        "http://0.0.0.0:80",
        "http://224.0.0.1:80",
    ],
)
def test_endpoint_rejects_non_worker_address(url):
    with pytest.raises(ValueError):
        endpoint(url)


def test_endpoint_normalizes_ipv6():
    assert endpoint("http://[2001:0db8::1]:80") == "http://[2001:db8::1]:80"


def test_rejects_partial_or_duplicate_group():
    with pytest.raises(ValueError):
        create_app("m", prefill=["http://127.0.0.1:8001"])
    with pytest.raises(ValueError):
        create_app(
            "m", prefill=["http://127.0.0.1:8001"], decode=["http://127.0.0.1:8001"]
        )


def test_hybrid_checks_model_and_does_not_expose_node_mutations():
    with (
        engine("H") as (url, calls, state),
        TestClient(create_app("m", hybrid=[url])) as client,
    ):
        assert client.get("/health").status_code == 200
        assert client.get("/v1/models").json()["data"][0]["id"] == "m"
        for path in ("/nodes", "/nodes/add", "/docs", "/openapi.json"):
            assert client.get(path).status_code == 404
            assert client.post(path, json={"url": url}).status_code == 404
        assert (
            client.post("/v1/completions", json={"model": "not-m"}).status_code == 404
        )
        assert (
            client.post(
                "/v1/completions", json={"model": "m", "kv_transfer_params": {}}
            ).status_code
            == 400
        )
        assert not calls
        assert client.post(
            "/v1/chat/completions", json={"model": "m", "messages": []}
        ).json() == {"id": "H"}
        state["status"] = 302
        assert client.post("/v1/completions", json={"model": "m"}).status_code == 502


def test_pd_balances_prefills_and_keeps_transfer_context_and_stream():
    with ExitStack() as stack:
        p1, calls1, _ = stack.enter_context(engine("P"))
        p2, calls2, _ = stack.enter_context(engine("P"))
        d, decodes, _ = stack.enter_context(engine("D"))
        client = stack.enter_context(
            TestClient(create_app("m", prefill=[p1, p2], decode=[d]))
        )
        for _ in range(3):
            assert client.post("/v1/completions", json={"model": "m"}).json() == {
                "id": "D"
            }
        stream = client.post(
            "/v1/chat/completions", json={"model": "m", "stream": True}
        )
        assert stream.status_code == 200
        assert stream.content == b'data: {"id":"stream"}\n\ndata: [DONE]\n\n'
        assert len(calls1) == len(calls2) == 2
        prefill_ids = {rid for _, rid in calls1 + calls2}
        assert len(prefill_ids) == 4
        assert {rid for _, rid in decodes} == prefill_ids
        assert all(
            body["kv_transfer_params"]["remote_block_ids"] == [1] for body, _ in decodes
        )
        assert all(body["stream"] is False for body, _ in calls1 + calls2)


def test_pd_refuses_missing_or_failed_prefill_transfer():
    with (
        engine("P") as (p, prefills, pstate),
        engine("D") as (d, decodes, _),
        TestClient(create_app("m", prefill=[p], decode=[d])) as client,
    ):
        pstate["transfer"] = False
        assert client.post("/v1/completions", json={"model": "m"}).status_code == 502
        pstate.update(transfer=True, status=500)
        assert client.post("/v1/completions", json={"model": "m"}).status_code == 502
        assert len(prefills) == 2
        assert not decodes


def test_pd_not_ready_if_decode_does_not_serve_requested_model():
    with engine("P") as (p, prefills, _), engine("D") as (d, decodes, dstate):
        dstate["model"] = "other"
        with TestClient(create_app("m", prefill=[p], decode=[d])) as client:
            assert client.get("/health").status_code == 503
            assert client.get("/v1/models").json()["data"] == []
            assert (
                client.post("/v1/completions", json={"model": "m"}).status_code == 503
            )
            assert not prefills and not decodes


def test_pd_stream_error_is_not_successful_completion():
    with (
        engine("P") as (p, _, _),
        engine("D") as (d, decodes, dstate),
        TestClient(create_app("m", prefill=[p], decode=[d])) as client,
    ):
        dstate["status"] = 502
        reply = client.post("/v1/completions", json={"model": "m", "stream": True})
        assert len(decodes) == 1
        assert b'data: {"error"' in reply.content
        assert b"[DONE]" not in reply.content


def test_stream_clean_eof_emits_error_after_complete_frames():
    prefix = b'data: {"id":"stream"}\n\n'
    with (
        engine("P") as (p, _, _),
        engine("D") as (d, decodes, state),
        TestClient(create_app("m", prefill=[p], decode=[d])) as client,
    ):
        state["stream_body"] = prefix
        reply = client.post("/v1/chat/completions", json={"model": "m", "stream": True})
        assert reply.status_code == 200
        assert len(decodes) == 1
        assert reply.content.startswith(prefix)
        assert b'data: {"error"' in reply.content
        assert b"[DONE]" not in reply.content


def test_unterminated_done_is_not_forwarded_before_error():
    prefix = b'data: {"id":"stream"}\n\n'
    with (
        engine("H") as (h, _, state),
        TestClient(create_app("m", hybrid=[h])) as client,
    ):
        state["stream_body"] = prefix + b"data: [DONE]\n"
        reply = client.post("/v1/completions", json={"model": "m", "stream": True})
        assert reply.status_code == 200
        assert reply.content.startswith(prefix)
        assert b'data: {"error"' in reply.content
        assert b"[DONE]" not in reply.content


@pytest.mark.parametrize("separator", [b"\n", b"\r\n"])
def test_complete_stream_handles_marker_and_separator_split_at_every_byte(separator):

    partial = b'data: {"id":"stream"}' + separator * 2
    # Neither a marker within a multi-data frame nor a named error counts.
    multiline = b"data: [DONE]" + separator + b"data: additional" + separator * 2
    named_error = b"event: error" + separator + b"data: [DONE]" + separator * 2
    done = b"data: [DONE]" + separator * 2
    payload = partial + multiline + named_error + done

    async def fragments():
        for byte in payload:
            yield bytes([byte])
        raise AssertionError("read past the terminal frame")

    async def run():
        return [part async for part in _complete_vllm_events(fragments())]

    assert asyncio.run(run()) == [partial, multiline, named_error, done]


def test_incomplete_event_limit_is_fail_closed(monkeypatch):

    monkeypatch.setattr(router, "_MAX_VLLM_EVENT_BYTES", 32)

    async def fragments():
        yield b"data: " + b"x" * 25
        yield b"y" * 8

    async def run():
        return [part async for part in router._complete_vllm_events(fragments())]

    with pytest.raises(RuntimeError, match="event exceeded"):
        asyncio.run(run())


def test_client_cancellation_is_not_converted_to_success_or_an_sse_event():

    async def fragments():
        yield b'data: {"id":"stream"}\n\n'
        raise asyncio.CancelledError()

    async def run():
        events = _complete_vllm_events(fragments())
        assert await anext(events) == b'data: {"id":"stream"}\n\n'
        with pytest.raises(asyncio.CancelledError):
            await anext(events)

    asyncio.run(run())


def test_running_sidecar_fails_closed_after_last_decode_disappears():
    with (
        engine("P") as (p, prefills, _),
        engine("D") as (d, decodes, health),
        TestClient(create_app("m", prefill=[p], decode=[d])) as client,
    ):
        assert client.post("/v1/completions", json={"model": "m"}).json() == {"id": "D"}
        health["model"] = "unrelated"
        deadline = monotonic() + 6
        while client.get("/health").status_code == 200 and monotonic() < deadline:
            sleep(0.05)
        assert client.get("/health").status_code == 503
        assert client.post("/v1/completions", json={"model": "m"}).status_code == 503
        assert len(prefills) == len(decodes) == 1
