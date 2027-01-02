"""Compare the published runtime reference with the packaged runtime settings."""

import os
import re
import runpy
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
PFX = "TOKENFLASH_RUNTIME_"


@pytest.fixture(params=["docs", "docs-i18n/zh", "docs-i18n/ja", "docs-i18n/ko"])
def options(request):
    source = (ROOT / request.param / "environment-variables.md").read_text(
        encoding="utf-8"
    )
    matches = re.findall(
        r"^\| *\x60(TOKENFLASH_RUNTIME_\w+)\x60 *\| *(.*?) *\| *(.*?) *\|$",
        source,
        re.M,
    )
    result = {}
    for key, text, default in matches:
        assert key not in result
        assert text and default
        result[key] = re.findall(r"\x60([^\x60]+)\x60", default)
    return result


def variables():
    # Use a separate module namespace to avoid disturbing application caches.
    return runpy.run_path(str(ROOT / "tokenflash_runtime/envs.py"))["variables"]


def test_runtime_variable_reference(options):
    settings = variables()
    assert set(options) == set(settings)
    with patch.dict(os.environ, {}, clear=True):
        for key, get in settings.items():
            value = get()
            if key.endswith(("NO_PCI_CHECK", "DOCKER_CDI_SPECS_GENERATE")):
                continue  # platform and policy dependent
            documented = options[key]
            if value is None or value == {} or value == set():
                assert documented == [], key
            elif isinstance(value, dict):
                if len(value) == 1:
                    assert documented == [f"{k}={v}" for k, v in value.items()], key
            elif isinstance(value, set):
                if key.endswith("PCI_CLASS_PREFIXES"):
                    continue
                assert (
                    len(documented) == 1 and set(documented[0].split(",")) == value
                ), key
            else:
                expected = str(int(value) if isinstance(value, bool) else value)
                assert documented == [expected], key


@pytest.mark.parametrize("policy,expected", [("Env", False), ("CDI", True)])
def test_docker_policy_default(options, policy, expected):
    with patch.dict(
        os.environ, {PFX + "DOCKER_RESOURCE_INJECTION_POLICY": policy}, clear=True
    ):
        key = PFX + "DOCKER_CDI_SPECS_GENERATE"
        assert variables()[key]() is expected
        assert set(options[key]) == {"0", "1", "Env", "CDI"}


@pytest.mark.parametrize("release,bypass", [("linux", False), ("microsoft-wsl", True)])
def test_device_detection_default(options, release, bypass):
    key = PFX + "DETECT_NO_PCI_CHECK"
    with patch.dict(os.environ, {}, clear=True):
        get = variables()[key]
        with patch.dict(get.__globals__, get_os_release=lambda: release):
            assert get() is bypass
        assert options[key] == ["1", "0"]
