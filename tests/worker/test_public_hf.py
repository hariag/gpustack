import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
from pathlib import Path
import threading
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock

import aiohttp
import pytest

from tokenflash.utils import public_hf as hf

REPO = "Qwen/Qwen3-0.6B"
REV = "a" * 40
BASE = "https://hf-mirror.com"
META = f"{BASE}/api/models/{REPO}/revision/{REV}?blobs=true"
CONFIG = b'{"model_type":"example"}'
WEIGHT = b"weights"


def manifest():
    return {
        "id": REPO,
        "sha": REV,
        "private": False,
        "gated": False,
        "siblings": [
            {
                "rfilename": "config.json",
                "size": len(CONFIG),
                "blobId": hashlib.sha1(
                    f"blob {len(CONFIG)}\0".encode() + CONFIG
                ).hexdigest(),
            },
            {
                "rfilename": "files/model.safetensors",
                "size": len(WEIGHT),
                "lfs": {"sha256": hashlib.sha256(WEIGHT).hexdigest()},
            },
        ],
    }


class FakeSession:
    def __init__(self, *replies):
        self.calls = []
        self.replies = iter(replies)

    @asynccontextmanager
    async def get(self, url, **kwargs):
        self.calls.append(str(url))
        assert kwargs.get("allow_redirects") is False
        assert not kwargs.get("auth") and not kwargs.get("cookies")
        assert not kwargs.get("proxy") and not kwargs.get("headers")
        status, data = next(self.replies)

        async def stream(_size):
            assert status == 200
            yield data[:1]
            yield data[1:]

        yield Obj(
            status=status,
            content=Obj(iter_chunked=stream),
            headers={"Location": data} if status != 200 else {},
        )


@pytest.mark.asyncio
async def test_session_has_no_credentials_proxy_or_cookie_jar(monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "not-for-mirror")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid")
    async with hf.anonymous_session() as session:
        assert not session.trust_env
        assert isinstance(session.cookie_jar, aiohttp.DummyCookieJar)
        assert "Authorization" not in session.headers
        assert "Cookie" not in session.headers
    resolver = hf.PublicResolver(
        Obj(resolve=AsyncMock(return_value=[{"host": "10.1.2.3"}]))
    )
    with pytest.raises((ValueError, OSError)):
        await resolver.resolve("hf-mirror.com", 443)


@pytest.mark.parametrize(
    "url",
    [
        "http://hf-mirror.com/asset",
        "https://hf.co.evil.example/asset",
        "https://hf-mirror.com@127.0.0.1/asset",
        "https://hf-mirror.com:8443/asset",
        "https://huggingface.co.evil.example/asset",
        "https://example.org/asset?token=hidden",
        "https://hf-mirror.com/asset?access_token=hidden",
        "https://hf-mirror.com/asset?X-Amz-Signature=hidden",
        "https://hf-mirror.com/asset?X-Amz-Security-Token=hidden",
    ],
)
def test_anonymous_redirect_rejected_before_second_request(url):
    client = FakeSession((302, url))
    with pytest.raises(ValueError) as exc:
        asyncio.run(hf.public_json(client, META))
    assert "hidden" not in str(exc.value)
    assert client.calls == [META]


def test_signed_download_cannot_relay_data_back_to_the_mirror():
    client = FakeSession(
        (302, "https://us.aws.cdn.hf.co/file?Signature=anonymous"),
        (307, "https://hf-mirror.com/hidden"),
    )
    with pytest.raises(ValueError):
        asyncio.run(hf.public_json(client, META))
    assert len(client.calls) == 2


def test_public_metadata_size_limit_and_redirect_loop():
    with pytest.raises(ValueError, match="size limit"):
        asyncio.run(hf.public_json(FakeSession((200, b'{"large":123}')), META, 5))
    with pytest.raises(ValueError, match="redirect"):
        asyncio.run(hf.public_json(FakeSession(*[(307, META)] * 8), META))


@pytest.mark.parametrize(
    "override",
    [
        {"sha": "b" * 40},
        {"id": "other/model"},
        {"private": True},
        {"gated": "auto"},
        {"siblings": []},
        {"siblings": [{"rfilename": "a/../config.json"}]},
        {"siblings": [{"rfilename": "a\\bad"}]},
        {"siblings": [{"rfilename": "/outside"}]},
        {"siblings": [{"rfilename": ".tokenflash-revision"}]},
        {"siblings": [{"rfilename": "same"}, {"rfilename": "same"}]},
    ],
)
def test_rejects_untrusted_manifest(override):
    client = FakeSession((200, json.dumps({**manifest(), **override}).encode()))
    with pytest.raises(ValueError):
        asyncio.run(hf.public_manifest(client, REPO, REV))


def test_complete_snapshot_verifies_git_blob_and_lfs(tmp_path, monkeypatch):
    from tokenflash.worker import public_hf as worker

    client = FakeSession(
        (308, META.replace("hf-mirror.com", "huggingface.co")),
        (200, json.dumps(manifest()).encode()),
        (307, "/api/resolve-cache/models/file"),
        (200, CONFIG),
        (302, "https://cas-bridge.xethub.hf.co/a?X-Amz-Signature=anonymous"),
        (200, WEIGHT),
    )
    monkeypatch.setattr(worker, "anonymous_session", lambda: _session(client))
    worker.download_public_snapshot(REPO, REV, tmp_path)
    assert (tmp_path / "config.json").read_bytes() == CONFIG
    assert (tmp_path / "files/model.safetensors").read_bytes() == WEIGHT
    assert client.calls[0] == META
    assert client.calls[2] == f"{BASE}/{REPO}/resolve/{REV}/config.json"
    assert client.calls[4].endswith(f"/resolve/{REV}/files/model.safetensors")


@asynccontextmanager
async def _session(client):
    yield client


@pytest.mark.parametrize(
    "config,weight",
    [(CONFIG[:-1], WEIGHT), (b"X" * len(CONFIG), WEIGHT), (CONFIG, b"corrupt")],
)
def test_snapshot_rejects_incomplete_or_corrupt_bytes(
    tmp_path, monkeypatch, config, weight
):
    from tokenflash.worker import public_hf as worker

    replies = FakeSession(
        (200, json.dumps(manifest()).encode()), (200, config), (200, weight)
    )
    monkeypatch.setattr(worker, "anonymous_session", lambda: _session(replies))
    with pytest.raises(ValueError):
        worker.download_public_snapshot(REPO, REV, tmp_path)


def test_public_progress_uses_single_manifest_and_actual_bytes(tmp_path, monkeypatch):
    from tokenflash.worker import public_hf as worker

    client = FakeSession(
        (200, json.dumps(manifest()).encode()), (200, CONFIG), (200, WEIGHT)
    )
    monkeypatch.setattr(worker, "anonymous_session", lambda: _session(client))
    updates = []
    worker.download_public_snapshot(
        REPO, REV, tmp_path, progress=lambda *values: updates.append(values)
    )
    total = len(CONFIG) + len(WEIGHT)
    assert updates == [
        ("config.json", 1, total),
        ("config.json", len(CONFIG), total),
        ("files/model.safetensors", 1, total),
        ("files/model.safetensors", len(WEIGHT), total),
    ]
    assert client.calls == [
        META,
        f"{BASE}/{REPO}/resolve/{REV}/config.json",
        f"{BASE}/{REPO}/resolve/{REV}/files/model.safetensors",
    ]


@pytest.mark.parametrize("outcome", ["ready", "corrupt", "cancel"])
def test_pinned_public_progress_stops_before_terminal_state(
    tmp_path, monkeypatch, outcome
):
    from tokenflash.schemas.model_files import ModelFile, ModelFileStateEnum
    from tokenflash.utils.source_revision import revision_index
    from tokenflash.worker import model_file_manager as manager, public_hf as worker

    model = ModelFile(
        id=10, worker_id=3, source="huggingface", huggingface_repo_id=REPO
    )
    model.source_index = revision_index(model, 3, REV, BASE)
    client = FakeSession(
        (200, json.dumps(manifest()).encode()),
        (200, CONFIG),
        (200, b"corrupt" if outcome == "corrupt" else WEIGHT),
    )
    monkeypatch.setattr(worker, "anonymous_session", lambda: _session(client))
    monkeypatch.setattr(manager, "setup_logging", Mock())
    monkeypatch.setattr(manager, "read_worker_token", Mock(return_value="worker-only"))
    monkeypatch.setattr(manager, "ClientSet", Mock())
    sdk = Mock(side_effect=AssertionError("Unexpected SDK download"))
    monkeypatch.setattr(manager.downloaders, "hf_snapshot_download", sdk)
    config = Mock(cache_dir=str(tmp_path), huggingface_token="private")
    cancelled = threading.Event()
    task = manager.ModelFileDownloadTask(model, config, cancelled)
    task._setup_instance_log_files = Mock()
    task._ensure_model_file_size_and_paths = Mock()
    task.hijack_tqdm_progress = Mock()
    task._log_update_interval = 0
    partial = threading.Event()
    updates, reporters = [], set()
    total = len(CONFIG) + len(WEIGHT)

    def update(_id, **data):
        updates.append(data)
        if "state" not in data:
            reporters.add(threading.current_thread())
            if data["download_progress"] == round(100 * len(CONFIG) / total, 2):
                partial.set()

    task._update_model_file = update
    get = client.get

    @asynccontextmanager
    async def pause_after_config(url, **kwargs):
        if str(url).endswith("/model.safetensors"):
            if not partial.wait(2):
                raise RuntimeError("No intermediate progress before weight transfer")
            if outcome == "cancel":
                cancelled.set()
        async with get(url, **kwargs) as response:
            yield response

    client.get = pause_after_config
    task.run()
    sdk.assert_not_called()
    task._ensure_model_file_size_and_paths.assert_not_called()
    task.hijack_tqdm_progress.assert_not_called()
    assert partial.is_set()
    assert len(reporters) == 1 and not next(iter(reporters)).is_alive()
    progress = [u["download_progress"] for u in updates if "state" not in u]
    assert progress == sorted(set(progress)) and max(progress) <= 99
    if outcome == "cancel":
        assert not any("state" in u for u in updates)
    elif outcome == "corrupt":
        assert updates[-1]["state"] == ModelFileStateEnum.ERROR
    else:
        assert progress[-1] == 99
        assert updates[-1]["state"] == ModelFileStateEnum.READY
        assert updates[-1]["download_progress"] == 100
        assert updates[-1]["size"] == total
        cached = manager.ModelFileDownloadTask(model, config, cancelled)
        cached._setup_instance_log_files = Mock()
        cached._update_model_file = Mock()
        cached.run()
        cached._update_model_file.assert_called_once()
        assert cached._update_model_file.call_args.kwargs == updates[-1]
    assert len(client.calls) == 3


def test_explicit_public_endpoint_never_reuses_or_passes_sdk_token(
    tmp_path, monkeypatch
):
    from tokenflash.schemas.model_files import ModelFile
    from tokenflash.utils.source_revision import revision_index
    from tokenflash.worker import downloaders

    def sdk(**kwargs):
        assert kwargs["token"] == "sdk-only"
        (Path(kwargs["local_dir"]) / "config.json").write_bytes(b"normal")

    def mirror(repo_id, revision, directory, cancel_check, progress=None):
        assert repo_id == REPO and revision == REV
        assert progress is callback
        (directory / "config.json").write_bytes(CONFIG)

    model = ModelFile(
        id=10, worker_id=3, source="huggingface", huggingface_repo_id=REPO
    )
    official = Mock(side_effect=sdk)
    monkeypatch.setattr(downloaders, "hf_snapshot_download", official)
    public = Mock(side_effect=mirror)
    monkeypatch.setattr(downloaders, "download_public_snapshot", public)
    callback = Mock()
    kwargs = {
        "cache_dir": str(tmp_path),
        "huggingface_token": "sdk-only",
        "public_hf_progress": callback,
    }
    model.source_index = revision_index(model, 3, REV, BASE)
    mirrored = downloaders.download_model(model, **kwargs)
    official.assert_not_called()
    public.assert_called_once()
    model.source_index = revision_index(model, 3, REV)
    original = downloaders.download_model(model, **kwargs)
    assert mirrored != original
    official.assert_called_once()
    public.assert_called_once()
