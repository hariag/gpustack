"""The help build must not expose the retired standalone image tool."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("lang", ["en", "zh", "ja", "ko"])
def test_help_links_to_offline_image_instructions(lang):
    tree = ROOT / ("docs" if lang == "en" else f"docs-i18n/{lang}")
    instructions = tree / "installation/air-gapped.md"
    content = instructions.read_text(encoding="utf-8")
    assert "#container-images" in content
    assert "tokenflash list-images" in content
    assert "image-selector/" not in content
    assert not (tree / "image-selector").exists()
    for file in [ROOT / "mkdocs.yml", ROOT / f"docs-i18n/mkdocs/{lang}.yml"]:
        if file.exists():
            config = file.read_text(encoding="utf-8")
            assert "image-selector/" not in config
            assert "Container Image Selector" not in config


@pytest.mark.parametrize("lang", ["en", "zh", "ja", "ko"])
def test_help_references_local_cluster_and_registry_prerequisites(lang):
    tree = ROOT / ("docs" if lang == "en" else f"docs-i18n/{lang}")
    guides = tree / "user-guide"
    deployment = (guides / "built-in-inference-backends.md").read_text("utf-8")
    assert "../installation/air-gapped.md#container-images" in deployment
    for name in (
        "CosyVoice-300M-Instruct",
        "CosyVoice-300M-SFT",
        "CosyVoice-300M",
        "CosyVoice2-0.5B",
    ):
        assert f"https://huggingface.co/FunAudioLLM/{name})" in deployment
    maintenance = (guides / "gpuservice-instances.md").read_text("utf-8")
    assert "kubectl get localqueues.kueue.x-k8s.io" in maintenance
    assert "cleanup-v0.5-orphans.sh" not in maintenance
    for link in (
        "https://huggingface.co/tokenflash/",
        "https://modelscope.cn/models/tokenflash/",
        "https://hub.docker.com/r/tokenflash/runner",
        "https://raw.githubusercontent.com/tokenflash/",
    ):
        assert link not in deployment + maintenance
