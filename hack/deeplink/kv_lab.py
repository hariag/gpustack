"""Lab-only synthetic DeepLink runner; optional subscriber binding is loopback only."""

import argparse
import asyncio
import ipaddress
import json
import re
from collections import Counter
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex
from urllib.parse import urlsplit

import httpx
import zmq
import zmq.asyncio
from dlrouter.constants import EngineRole
from kv_residency import KVScope, PrefillKVResidency, _tokens_ok
from kv_routing import CanonicalPrompt, PrefillRouting
from router import create_app, endpoint
from zmq.utils.monitor import parse_monitor_message

_CHAT = "/v1/chat/completions"
_TOPIC = re.compile(r"[A-Za-z0-9._-]{8,100}\Z")
_MAX_RENDER = 1 << 20
_MAX_EVENT = 2 << 20
_WIRE_AGE = 5.0


def _loopback_http(url: str) -> str:
    url = endpoint(url)
    if not ipaddress.ip_address(urlsplit(url).hostname).is_loopback:
        raise ValueError("Lab HTTP targets require explicit loopback tunnels")
    return url


def _loopback_zmq(url: str) -> str:
    # Only a literal loopback TCP address is eligible, regardless of direction.
    if not url.startswith("tcp://"):
        raise ValueError("Lab PUB requires an explicit loopback TCP tunnel")
    return "tcp://" + _loopback_http("http://" + url[6:])[7:]


@dataclass(frozen=True)
class Source:
    worker_url: str
    tunnel: str
    epoch_topic: str
    subscriber_mode: str = "connect"


def _source(item: dict) -> Source:
    topic = item["epoch_topic"]
    if not isinstance(topic, str) or not _TOPIC.fullmatch(topic):
        raise ValueError("Use a distinct publisher topic with a unique process epoch")
    mode = item.get("subscriber_mode", "connect")
    if mode not in ("connect", "bind"):
        raise ValueError("subscriber_mode must be connect or bind")
    return Source(
        _loopback_http(item["worker_url"]), _loopback_zmq(item["tunnel"]), topic, mode
    )


class LoopbackRenderer:
    def __init__(self, client: httpx.AsyncClient, url: str, fingerprint: str) -> None:
        self._client = client
        self._url = _loopback_http(url) + _CHAT + "/render"
        self._fingerprint = fingerprint

    async def __call__(self, path: str, payload: dict) -> CanonicalPrompt | None:
        if path != _CHAT:
            return None
        async with self._client.stream(
            "POST",
            self._url,
            json=payload,
            headers={"Accept-Encoding": "identity"},
            follow_redirects=False,
        ) as response:
            if (
                response.status_code != 200
                or response.headers.get("content-encoding", "identity") != "identity"
                or not response.headers.get("content-type", "").startswith(
                    "application/json"
                )
            ):
                return None
            raw = bytearray()
            async for chunk in response.aiter_bytes():
                if len(raw) + len(chunk) > _MAX_RENDER:
                    return None
                raw.extend(chunk)
        body = json.loads(raw)
        tokens = body.get("token_ids") if type(body) is dict else None
        if type(tokens) is not list or not tokens or not _tokens_ok(tokens):
            return None
        return CanonicalPrompt(self._fingerprint, tuple(tokens))


def accept_lab_frames(
    index: PrefillKVResidency, source: Source, frames: list[bytes]
) -> bool:
    if len(frames) != 3 or frames[0] != source.epoch_topic.encode("ascii"):
        index.invalidate()
        return False
    return index.apply_frame(
        source.epoch_topic, frames[1], frames[2], max_wire_age=_WIRE_AGE
    )


async def consume_events(
    context: zmq.asyncio.Context,
    source: Source,
    index: PrefillKVResidency,
    started: asyncio.Event,
) -> None:
    socket = context.socket(zmq.SUB)
    socket.setsockopt(zmq.LINGER, 0)
    socket.setsockopt(zmq.RCVHWM, 64)
    socket.setsockopt(zmq.MAXMSGSIZE, _MAX_EVENT)
    topic = source.epoch_topic.encode("ascii")
    socket.setsockopt(zmq.SUBSCRIBE, topic)
    mask = zmq.EVENT_HANDSHAKE_SUCCEEDED | zmq.EVENT_DISCONNECTED | zmq.EVENT_CLOSED
    monitor = socket.get_monitor_socket(events=mask)
    poller = zmq.asyncio.Poller()
    poller.register(socket, zmq.POLLIN)
    poller.register(monitor, zmq.POLLIN)
    try:
        tunnel = _loopback_zmq(source.tunnel)
        if source.subscriber_mode == "connect":
            socket.connect(tunnel)
        elif source.subscriber_mode == "bind":
            socket.bind(tunnel)
        else:
            raise ValueError("subscriber_mode must be connect or bind")
        while True:
            ready = dict(await poller.poll(timeout=100))
            if monitor in ready:
                message = parse_monitor_message(await monitor.recv_multipart())
                event = message["event"]
                if event == zmq.EVENT_HANDSHAKE_SUCCEEDED:
                    if started.is_set():
                        return  # Never reuse an epoch across transport reconnects.
                    index.begin(source.epoch_topic)
                    started.set()
                elif started.is_set():
                    return
            if socket in ready:
                frames = await socket.recv_multipart()
                if not started.is_set():
                    continue
                if not accept_lab_frames(index, source, frames):
                    return
    except (ValueError, zmq.ZMQError):
        return
    finally:
        index.invalidate()
        monitor.close(linger=0)
        socket.close(linger=0)


async def _wait_feed(
    index: PrefillKVResidency, scope: KVScope, ids: tuple[int, ...]
) -> bool:
    deadline = asyncio.get_running_loop().time() + 5
    while asyncio.get_running_loop().time() < deadline:
        if index.score(scope, ids) > 0:
            return True
        await asyncio.sleep(0.02)
    return False


def _payload(model: str, salt: str | None = None) -> dict:
    data = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": "A synthetic cache experiment. "
                + "Amber blue stone cloud. " * 194
                + "Answer with the word done.",
            }
        ],
        "max_tokens": 8,
        "temperature": 0,
    }
    if salt is not None:
        data["cache_salt"] = salt
    return data


async def run(config: dict, mode: str, count: int) -> dict:
    model = config["model"]
    sources = [_source(item) for item in config["prefill"]]
    decode = [_loopback_http(url) for url in config["decode"]]
    if (
        len(sources) != 2
        or not 1 <= len(decode) <= 4
        or any(
            len({getattr(s, key) for s in sources}) != 2
            for key in ("worker_url", "tunnel", "epoch_topic")
        )
        or len({*decode, *(item.worker_url for item in sources)}) != len(decode) + 2
    ):
        raise ValueError(
            "Lab requires two distinct Prefills and one to four distinct Decodes"
        )
    scope = KVScope(
        "synthetic-lab",
        config["model_generation"],
        config["renderer_fingerprint"],
        token_hex(24),
    )
    warm = sources[1].worker_url
    feeds = {
        s.worker_url: PrefillKVResidency(scope, block_size=config["block_size"])
        for s in sources
    }
    labels = dict(
        zip(
            [*(s.worker_url for s in sources), *decode],
            ["P1", "P2", *(f"D{i + 1}" for i in range(len(decode)))],
        )
    )
    placements = Counter()
    preferences = Counter()

    def observe(role, url, preferred):
        if role in (EngineRole.PREFILL, EngineRole.DECODE):
            placements[labels[url]] += 1
            if preferred:
                preferences[labels[url]] += 1

    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(
            httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False)
        )
        renderer = LoopbackRenderer(
            client, config["renderer_url"], scope.renderer_fingerprint
        )
        policy = (
            PrefillRouting(scope, renderer, feeds, render_timeout=0.20)
            if mode == "aware"
            else None
        )
        app = create_app(
            model,
            prefill=[s.worker_url for s in sources],
            decode=decode,
            prefill_routing=policy,
            route_observer=observe,
        )
        await stack.enter_async_context(app.router.lifespan_context(app))
        sidecar = await stack.enter_async_context(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://lab"
            )
        )
        tasks = []
        context = None
        try:
            if policy is not None:
                context = zmq.asyncio.Context()
                ready = [asyncio.Event() for _ in sources]
                for source, event in zip(sources, ready, strict=True):
                    tasks.append(
                        asyncio.create_task(
                            consume_events(
                                context, source, feeds[source.worker_url], event
                            )
                        )
                    )
                await asyncio.wait_for(
                    asyncio.gather(*(event.wait() for event in ready)), 5
                )
                # PUB/SUB subscriptions propagate after the ZMTP handshake.
                await asyncio.sleep(0.2)
            seed = _payload(model, scope.cache_salt)
            seed_response = await client.post(
                warm + _CHAT, json={**seed, "max_tokens": 1}
            )
            if seed_response.status_code != 200:
                raise RuntimeError("Synthetic seed failed")
            if policy is not None:
                canonical = await asyncio.wait_for(renderer(_CHAT, seed), 2)
                if canonical is None or not await _wait_feed(
                    feeds[warm], scope, canonical.token_ids
                ):
                    raise RuntimeError(
                        "Exact renderer IDs did not match the warm Prefill's live GPU events"
                    )
                if feeds[sources[0].worker_url].score(scope, canonical.token_ids):
                    raise RuntimeError(
                        "Warm prefix was already present on the control Prefill"
                    )
            failures = 0
            for _ in range(count):
                payload = _payload(model, scope.cache_salt if policy is None else None)
                response = await sidecar.post(_CHAT, json=payload)
                if response.status_code != 200:
                    failures += 1
                    continue
                data = response.json()
                if type(data) is not dict or not data.get("choices"):
                    failures += 1
            return {
                "mode": mode,
                "requests": count,
                "successful_responses": count - failures,
                "worker_placements": dict(placements),
                "authoritative_prefill_preferences": dict(preferences),
                "expectations_met": failures == 0
                and (
                    preferences.get("P2", 0) == count
                    if mode == "aware"
                    else not preferences
                    and abs(placements["P1"] - placements["P2"]) <= 1
                ),
            }
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if context is not None:
                context.term()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--mode", choices=("rr", "aware"), required=True)
    parser.add_argument("--count", type=int, default=8)
    args = parser.parse_args()
    if not 2 <= args.count <= 16:
        parser.error("--count must be between 2 and 16")
    try:
        with args.config.open("rb") as stream:
            contents = stream.read(65537)
        if len(contents) > 65536:
            raise ValueError("Configuration file too large")
        config = json.loads(contents)
        result = asyncio.run(run(config, args.mode, args.count))
    except (
        KeyError,
        OSError,
        TypeError,
        ValueError,
        httpx.HTTPError,
        RuntimeError,
    ) as exc:
        # Report categories only; no prompts, tokens, cache salts or service bodies.
        parser.exit(2, f"Lab verification aborted: {type(exc).__name__}\n")
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(0 if result["expectations_met"] else 1)


if __name__ == "__main__":
    main()
