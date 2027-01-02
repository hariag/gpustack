import json
from types import SimpleNamespace

import pytest

from tokenflash.schemas.models import SourceEnum
from tokenflash.utils import hub, model_defaults

WAN = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"
QWEN = "Qwen/Qwen3-0.6B"


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    for key in (
        "MODELSCOPE_DOMAIN",
        "MODELSCOPE_ENDPOINT",
        "MODELSCOPE_PREFER_AI_SITE",
        "TOKENFLASH_MODEL_DEFAULTS",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(
        hub, "get_global_config", lambda: SimpleNamespace(cache_dir=str(tmp_path))
    )
    monkeypatch.setattr(
        hub, "modelscope_snapshot_download", lambda **kw: pytest.fail("network access")
    )
    model_defaults._manifest.cache_clear()
    yield
    model_defaults._manifest.cache_clear()


def test_defaults_verified_and_independent():
    manifest = model_defaults._manifest()
    for repo, entries in manifest.items():
        for name, entry in entries.items():
            assert repo in entry["origin"] and name in entry["origin"]
            data = model_defaults.read_model_default(repo, name, None)
            assert isinstance(data, dict) and data
            data.clear()
            assert model_defaults.read_model_default(repo, name, None)


def test_diffusers_without_network(tmp_path):
    model = SimpleNamespace(source=SourceEnum.MODEL_SCOPE, model_scope_model_id=WAN)
    index = hub.get_diffusers_model_index(model)
    assert index["_class_name"] == "WanPipeline"
    assert not (tmp_path / "modelscope").exists()


def test_pretrained_config_without_network():
    model = SimpleNamespace(source=SourceEnum.MODEL_SCOPE, model_scope_model_id=QWEN)
    assert hub.get_pretrained_config(model).model_type == "qwen3"


def test_explicit_local_config_has_priority(tmp_path):
    override = tmp_path / "model_scope" / WAN / "model_index.json"
    override.parent.mkdir(parents=True)
    override.write_text(json.dumps({"_class_name": "PrivatePipeline"}))
    assert model_defaults.read_model_default(WAN, override.name, str(tmp_path)) == {
        "_class_name": "PrivatePipeline"
    }
    override.write_text("{")
    with pytest.raises(json.JSONDecodeError):
        model_defaults.read_model_default(WAN, override.name, str(tmp_path))


@pytest.mark.parametrize(
    "key,value",
    [
        ("MODELSCOPE_DOMAIN", "mirror.example.invalid"),
        ("MODELSCOPE_ENDPOINT", "https://mirror.example.invalid"),
        ("TOKENFLASH_MODEL_DEFAULTS", "off"),
    ],
)
def test_custom_source_uses_original_resolver(key, value, monkeypatch):
    monkeypatch.setenv(key, value)
    assert model_defaults.read_model_default(WAN, "model_index.json", None) is None


@pytest.mark.parametrize(
    "repo,name",
    [
        ("Other/Wan2.2-TI2V-5B-Diffusers", "model_index.json"),
        (WAN, "weights.safetensors"),
        (WAN, "transformer/config.json"),
        (WAN.lower(), "model_index.json"),
        (None, "config.json"),
    ],
)
def test_unknown_metadata_does_not_match(repo, name):
    assert model_defaults.read_model_default(repo, name, None) is None


def test_corrupt_bundle_fails_before_any_network_attempt(tmp_path, monkeypatch):
    (tmp_path / "manifest.json").write_text(
        json.dumps({WAN: {"model_index.json": {"sha256": "bad"}}})
    )
    path = tmp_path / WAN / "model_index.json"
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    monkeypatch.setattr(model_defaults, "_ROOT", tmp_path)
    with pytest.raises(ValueError, match="checksum mismatch"):
        model_defaults.read_model_default(WAN, path.name, None)
