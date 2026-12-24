"""Lab side-channel verification with actual ZMTP over TCP, no GPU claims."""

import asyncio
import socket
from time import time

import httpx
import msgpack
import pytest
import zmq
import zmq.asyncio
from kv_lab import (
    LoopbackRenderer,
    Source,
    _loopback_http,
    _loopback_zmq,
    _source,
    accept_lab_frames,
    consume_events,
)
from kv_residency import KVScope, PrefillKVResidency

SCOPE = KVScope("synthetic", "local-model", "local-renderer", "scope-salt")
TOKENS = (10, 11, 12)
TOPIC = "Prefill-A-epoch-1"


def payload(ts):
    return msgpack.packb(
        [
            ts,
            [
                {
                    "type": "BlockStored",
                    "block_hashes": [b"x" * 32],
                    "parent_block_hash": None,
                    "token_ids": list(TOKENS[:2]),
                    "block_size": 2,
                    "medium": "GPU",
                    "lora_id": None,
                    "lora_name": None,
                    "group_idx": 0,
                    "extra_keys": [[SCOPE.cache_salt]],
                }
            ],
            0,
        ],
        use_bin_type=True,
    )


def test_renderer_is_path_and_response_contract_bound():
    async def scenario():
        requests = []

        def handler(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(200, json={"token_ids": list(TOKENS)})
            return httpx.Response(302, headers={"location": "/unexpected"})

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), follow_redirects=True
        ) as client:
            renderer = LoopbackRenderer(
                client, "http://127.0.0.1:8750", "local-renderer"
            )
            assert await renderer("/v1/completions", {}) is None
            result = await renderer("/v1/chat/completions", {"model": "m"})
            assert (
                result.token_ids == TOKENS
                and result.renderer_fingerprint == "local-renderer"
            )
            assert requests[0].url.path == "/v1/chat/completions/render"
            assert await renderer("/v1/chat/completions", {"model": "m"}) is None
            assert len(requests) == 2

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "url", ["http://8.8.8.8:80", "http://127.0.0.1:90/", "http://localhost:80"]
)
def test_renderer_accepts_only_explicit_loopback(url):
    with pytest.raises(ValueError):
        _loopback_http(url)


@pytest.mark.parametrize(
    "url", ["tcp://0.0.0.0:90", "ipc:///tmp/untrusted", "tcp://example.com:90"]
)
def test_subscriber_accepts_only_explicit_loopback(url):
    with pytest.raises(ValueError):
        _loopback_zmq(url)


@pytest.mark.parametrize("fault", ["sequence_gap", "stale_wire_time", "wrong_topic"])
def test_multipart_wire_gate_and_failure_close(fault):
    source = Source("http://127.0.0.1:8750", "tcp://127.0.0.1:15557", TOPIC)
    index = PrefillKVResidency(SCOPE, block_size=2)
    index.begin(TOPIC)
    topic = TOPIC.encode()
    assert accept_lab_frames(
        index, source, [topic, (10).to_bytes(8, "big"), payload(time())]
    )
    assert index.score(SCOPE, TOKENS) == 2
    assert not accept_lab_frames(
        index,
        source,
        [
            topic + b"-other" if fault == "wrong_topic" else topic,
            (12 if fault == "sequence_gap" else 11).to_bytes(8, "big"),
            payload(time() - (60 if fault == "stale_wire_time" else 0)),
        ],
    )
    assert index.score(SCOPE, TOKENS) == 0


@pytest.mark.parametrize("fault", ["sequence_gap", "stale_wire_time", "wrong_topic"])
def test_native_zmtp_pub_socket(fault):
    async def scenario():
        ctx = zmq.asyncio.Context()
        publisher = ctx.socket(zmq.XPUB)
        publisher.linger = 0
        # Forward a pair of real ZMTP streams over a Python loopback relay.
        # This models a byte-preserving tunnel without libzmq's TCP bind
        # (which asks the cloud sandbox to enumerate network interfaces).
        connections = asyncio.Queue()

        async def accept(reader, writer):
            await connections.put((reader, writer))

        async def forward(reader, writer):
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()

        server = await asyncio.start_server(accept, "127.0.0.1", 0)
        url = f"tcp://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        publisher.connect(url)
        source = Source("http://127.0.0.1:8750", url, TOPIC)
        index = PrefillKVResidency(SCOPE, block_size=2)
        started = asyncio.Event()
        task = asyncio.create_task(consume_events(ctx, source, index, started))
        topic = TOPIC.encode()
        pipes, writers = [], []
        try:
            a, b = await asyncio.wait_for(
                asyncio.gather(connections.get(), connections.get()), 3
            )
            writers = [a[1], b[1]]
            pipes = [
                asyncio.create_task(forward(a[0], b[1])),
                asyncio.create_task(forward(b[0], a[1])),
            ]
            await asyncio.wait_for(started.wait(), 3)
            assert await asyncio.wait_for(publisher.recv(), 3) == b"\x01" + topic
            await publisher.send_multipart(
                [topic, (10).to_bytes(8, "big"), payload(time())]
            )
            deadline = asyncio.get_running_loop().time() + 3
            while (
                not index.score(SCOPE, TOKENS)
                and asyncio.get_running_loop().time() < deadline
            ):
                await asyncio.sleep(0.02)
            assert index.score(SCOPE, TOKENS) == 2
            await publisher.send_multipart(
                [
                    topic + b"-other" if fault == "wrong_topic" else topic,
                    (12 if fault == "sequence_gap" else 11).to_bytes(8, "big"),
                    payload(time() - (60 if fault == "stale_wire_time" else 0)),
                ]
            )
            await asyncio.wait_for(task, 3)
            assert index.score(SCOPE, TOKENS) == 0
        finally:
            for job in [task, *pipes]:
                job.cancel()
            await asyncio.gather(task, *pipes, return_exceptions=True)
            for writer in writers:
                writer.close()
            server.close()
            await server.wait_closed()
            publisher.close()
            ctx.term()

    asyncio.run(scenario())


def test_connect_is_default_and_bind_requires_a_literal_loopback():
    config = {
        "worker_url": "http://127.0.0.1:8750",
        "tunnel": "tcp://127.0.0.1:15557",
        "epoch_topic": TOPIC,
    }
    assert _source(config).subscriber_mode == "connect"
    assert _source({**config, "subscriber_mode": "bind"}).subscriber_mode == "bind"
    with pytest.raises(ValueError, match="subscriber_mode"):
        _source({**config, "subscriber_mode": "listen"})
    with pytest.raises(ValueError):
        _source({**config, "subscriber_mode": "bind", "tunnel": "tcp://0.0.0.0:15557"})


def test_real_connecting_publisher_drives_loopback_bound_subscriber():
    async def scenario():
        ctx = zmq.asyncio.Context()
        publisher = ctx.socket(zmq.XPUB)
        publisher.linger = 0
        with socket.socket() as temporary:
            temporary.bind(("127.0.0.1", 0))
            port = temporary.getsockname()[1]
        url = f"tcp://127.0.0.1:{port}"
        source = Source("http://127.0.0.1:8750", url, TOPIC, "bind")
        index = PrefillKVResidency(SCOPE, block_size=2)
        started = asyncio.Event()
        task = asyncio.create_task(consume_events(ctx, source, index, started))
        topic = TOPIC.encode()
        try:
            publisher.connect(url)
            await asyncio.wait_for(started.wait(), 3)
            assert await asyncio.wait_for(publisher.recv(), 3) == b"\x01" + topic
            await publisher.send_multipart(
                [topic, (10).to_bytes(8, "big"), payload(time())]
            )
            deadline = asyncio.get_running_loop().time() + 3
            while (
                not index.score(SCOPE, TOKENS)
                and asyncio.get_running_loop().time() < deadline
            ):
                await asyncio.sleep(0.02)
            assert index.score(SCOPE, TOKENS) == 2
            publisher.close()
            await asyncio.wait_for(task, 3)
            assert index.score(SCOPE, TOKENS) == 0
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if not publisher.closed:
                publisher.close()
            ctx.term()

    asyncio.run(scenario())
