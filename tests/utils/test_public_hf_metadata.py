from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from tokenflash.utils import public_hf_metadata as metadata

REPO = "Qwen/Qwen3-0.6B"
ENDPOINT = "https://hf-mirror.com"
SHA = "12" * 20


def model(sha=SHA):
    return SimpleNamespace(
        source="huggingface",
        huggingface_repo_id=REPO,
        env={"TOKENFLASH_HF_ENDPOINT": ENDPOINT, "TOKENFLASH_SOURCE_REVISION": sha},
        categories=["llm"],
    )


@pytest.fixture
def mirror(monkeypatch):
    calls = []
    client = object()
    monkeypatch.setattr(metadata, "monotonic", lambda: 20)

    @asynccontextmanager
    async def anonymous():
        yield client

    async def manifest(session, repo, revision):
        assert session is client
        calls.append((repo, revision))
        return {
            "siblings": [
                {"rfilename": "model.safetensors", "size": 123},
                {"rfilename": "model.bin", "size": 456},
                {"rfilename": "extra/model.safetensors", "size": 789},
                {"rfilename": "config.json", "size": 60},
            ]
        }

    async def read(session, url, max_bytes):
        assert session is client
        assert 0 < max_bytes <= 4 * 1024 * 1024
        calls.append(url)
        return {"model_type": "qwen3"}

    monkeypatch.setattr(metadata, "anonymous_session", anonymous)
    monkeypatch.setattr(metadata, "public_manifest", manifest)
    monkeypatch.setattr(metadata, "public_json", read)
    metadata._cached_metadata.cache_clear()
    yield calls
    metadata._cached_metadata.cache_clear()


def test_metadata_uses_only_pinned_public_files(mirror):
    repo = metadata.public_snapshot(model())
    assert repo.read_json("model_index.json") is None
    assert repo.read_json("config.json") == {"model_type": "qwen3"}
    assert {f["name"] for f in repo.files(root_only=True)} == {
        "config.json",
        "model.safetensors",
        "model.bin",
    }
    assert len(repo.files(root_only=False)) == 4
    assert mirror == [(REPO, SHA), f"{ENDPOINT}/{REPO}/resolve/{SHA}/config.json"]


def test_separate_revisions_and_default_source(mirror):
    other_sha = "34" * 20
    first = metadata.public_snapshot(model())
    second = metadata.public_snapshot(model(other_sha))
    assert first != second
    first.files(root_only=True)
    second.files(root_only=True)
    assert mirror == [(REPO, SHA), (REPO, other_sha)]
    normal = model()
    del normal.env["TOKENFLASH_HF_ENDPOINT"]
    assert metadata.public_snapshot(normal) is None
    assert metadata.metadata_source_key(normal, REPO) == REPO
    assert metadata.metadata_source_key(model(), REPO) != metadata.metadata_source_key(
        model(other_sha), REPO
    )


@pytest.mark.parametrize("sha", [None, "", "main", "0" * 39])
def test_invalid_revision_fails_before_any_metadata_call(mirror, sha):
    with pytest.raises(ValueError):
        metadata.public_snapshot(model(sha))
    assert not mirror


def test_metadata_expiry_and_caller_mutation(mirror, monkeypatch):
    repo = metadata.public_snapshot(model())
    config = repo.read_json("config.json")
    config["model_type"] = "changed"
    assert repo.read_json("config.json") == {"model_type": "qwen3"}
    assert len(mirror) == 2
    monkeypatch.setattr(metadata, "monotonic", lambda: 90)
    repo.read_json("config.json")
    assert len(mirror) == 4


@pytest.mark.parametrize("filename", ["../config.json", "config.json?key", "model.bin"])
def test_only_root_metadata_can_be_read(mirror, filename):
    with pytest.raises(ValueError):
        metadata.public_snapshot(model()).read_json(filename)
    assert not mirror


def test_oversized_json_rejected_before_download(mirror, monkeypatch):
    async def manifest(*args):
        return {"siblings": [{"rfilename": "config.json", "size": 64 * 1024 * 1024}]}

    monkeypatch.setattr(metadata, "public_manifest", manifest)
    with pytest.raises(ValueError):
        metadata.public_snapshot(model()).read_json("config.json")
    assert not mirror


def test_metadata_failure_does_not_poison_a_retry(mirror, monkeypatch):
    repo = metadata.public_snapshot(model())

    async def unavailable(*args):
        raise ValueError("public manifest unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(metadata, "public_manifest", unavailable)
        with pytest.raises(ValueError, match="manifest unavailable"):
            repo.read_json("config.json")
    assert repo.read_json("config.json") == {"model_type": "qwen3"}


def test_hub_integration_never_opens_sdk(mirror, monkeypatch):
    from tokenflash.utils import hub

    def forbidden(*args, **kwargs):
        pytest.fail("Anonymous model metadata must not use the HF SDK")

    monkeypatch.setattr(hub, "HfApi", forbidden)
    monkeypatch.setattr(hub, "HfFileSystem", forbidden)
    monkeypatch.setattr(hub.PretrainedConfig, "get_config_dict", forbidden)
    monkeypatch.setattr(hub.model_config, "safe_pretrained_config_from_dict", dict)
    spec = model()
    hub.auth_check(spec, huggingface_token="unused")
    assert hub.get_model_weight_size(spec, token="unused") == 123
    assert hub.get_diffusers_model_index(spec, token="unused") is None
    assert hub.get_pretrained_config(spec)["model_type"] == "qwen3"
    assert mirror == [(REPO, SHA), f"{ENDPOINT}/{REPO}/resolve/{SHA}/config.json"]


def test_worker_integration_reads_only_verified_local_config(monkeypatch):
    from tokenflash.worker.backends import base

    def forbidden(*args, **kwargs):
        pytest.fail("An already verified snapshot must not re-fetch metadata")

    monkeypatch.setattr(base, "get_pretrained_config", forbidden)
    local = object()
    server = SimpleNamespace(
        _model=model(),
        _pretrained_config_initialized=False,
        _load_pretrained_config_from_local_config_json=lambda: local,
    )
    assert base.InferenceServer._get_pretrained_config(server) is local
    assert server._pretrained_config_initialized


@pytest.mark.asyncio
async def test_scheduler_integration_never_uses_default_hub_or_cache(
    mirror, monkeypatch
):
    from tokenflash.policies.utils import _weight_size_cache_key
    from tokenflash.scheduler import calculator, evaluator

    def forbidden(*args, **kwargs):
        pytest.fail("Pinned public revisions must not use the default hub")

    monkeypatch.setattr(evaluator, "is_repo_cached", forbidden)
    monkeypatch.setattr(evaluator, "get_hugging_face_model_min_gguf_path", forbidden)
    spec = model()
    spec.huggingface_filename = None
    await evaluator._check_remote_repo_auth(SimpleNamespace(), spec)
    assert mirror == [(REPO, SHA)]
    for key in (calculator._pretrained_config_cache_key, _weight_size_cache_key):
        assert key(spec) != key(model("34" * 20))
    spec.huggingface_repo_id = "Qwen/Qwen3-GGUF"
    await evaluator.set_gguf_model_file_path(SimpleNamespace(), spec)
    assert spec.huggingface_filename is None


def _skip_spec(*, public=True, skip="1"):
    from tokenflash.schemas.model_sets import ModelSpec

    env = model().env if public else {}
    return ModelSpec(
        name="tiny",
        source="huggingface",
        huggingface_repo_id=REPO,
        distributed_inference_across_workers=False,
        env={**env, "TOKENFLASH_SKIP_MODEL_EVALUATION": skip},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("skip", ["1", "0"])
@pytest.mark.parametrize("failure", ["gated", "missing"])
async def test_skip_still_requires_a_public_snapshot(
    mirror, monkeypatch, skip, failure
):
    from tokenflash.scheduler import evaluator
    from tokenflash.utils import public_hf

    async def response(session, url):
        assert url == f"{ENDPOINT}/api/models/{REPO}/revision/{SHA}?blobs=true"
        if failure == "missing":
            raise ValueError("Public model download failed (HTTP 404)")
        return {"id": REPO, "sha": SHA, "private": False, "gated": "manual"}

    monkeypatch.setattr(metadata, "public_manifest", public_hf.public_manifest)
    monkeypatch.setattr(public_hf, "public_json", response)
    compatible, messages = await evaluator.evaluate_model_metadata(
        SimpleNamespace(), _skip_spec(skip=skip), []
    )
    assert not compatible
    assert ("ungated" if failure == "gated" else "404") in messages[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("public", [False, True])
async def test_skip_keeps_optional_metadata_behavior(mirror, monkeypatch, public):
    from tokenflash.scheduler import evaluator

    def ordinary_auth(**kwargs):
        raise ValueError("Ordinary hub access denied")

    async def architecture(*args, **kwargs):
        raise ValueError("Unknown architecture")

    if not public:
        monkeypatch.setattr(evaluator, "is_repo_cached", lambda *args: False)
        monkeypatch.setattr(evaluator, "auth_check", ordinary_auth)
    monkeypatch.setattr(evaluator, "_evaluate_model_architecture", architecture)
    assert await evaluator.evaluate_model_metadata(
        SimpleNamespace(huggingface_token=None), _skip_spec(public=public), []
    ) == (True, [])
    assert mirror == ([(REPO, SHA)] if public else [])
