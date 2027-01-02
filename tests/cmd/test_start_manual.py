"""Exercise the published examples with the same parser used by tokenflash start."""

import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from tokenflash.cmd import start
from tokenflash.config.config import Config
from tokenflash.gateway.ext_auth import ext_auth_override

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def parser(monkeypatch):
    # Keep unrelated plugins and the test runner's settings out of the built-in
    # option list. Validate real paths and URLs without updating global config.
    monkeypatch.setattr(start, "iter_plugin_classes", lambda: iter(()))
    monkeypatch.setattr(start, "set_global_config", lambda _: None)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    for name in tuple(os.environ):
        if name.startswith("TOKENFLASH_") or name == "POD_NAMESPACE":
            monkeypatch.delenv(name)
    p = argparse.ArgumentParser()
    start.start_cmd_options(p)
    return p


@pytest.fixture(params=["docs", "docs-i18n/zh", "docs-i18n/ja", "docs-i18n/ko"])
def manual(request):
    return (ROOT / request.param / "cli-reference/start.md").read_text(encoding="utf-8")


def test_all_public_options_are_documented(parser, manual):
    public = {
        flag
        for flag, action in parser._option_string_actions.items()
        if flag.startswith("--")
        and flag != "--help"
        and action.help != argparse.SUPPRESS
    }
    flags = re.findall(r"^\| [^|\n]*?\x60(--[a-z0-9-]+)\x60", manual, re.M)
    # The same registration flag serves two roles. Its meaning on a standalone
    # worker differs from its use when initializing a server.
    assert sorted(flags) == sorted([*public, "--token"])
    token_sections = [
        part
        for part in re.split(r"^### ", manual, flags=re.M)
        if re.search(r"^\| [^|\n]*?\x60--token\x60", part, re.M)
    ]
    assert len(token_sections) == 2
    assert "\x60--api-port\x60" in token_sections[0]
    assert "\x60--worker-port\x60" in token_sections[1]


def test_usage_plugin_version_matches_installed_bundle(manual):
    manifest = json.loads(
        (ROOT / "tokenflash_higress_plugins/manifest.json").read_bytes()
    )
    plugin = manifest["plugins"]["tokenflash-token-usage"]
    assert f"\x60{plugin['latest']}\x60" in manual
    assert "report_header_add" in manual and "\x60header_add\x60" in manual


def test_server_and_worker_start_independently(parser, manual, tmp_path, monkeypatch):
    examples = re.findall(r"^\x60{3}yaml\n(.*?)^\x60{3}$", manual, re.M | re.S)
    assert len(examples) == 2
    for role, body in zip(("server", "worker"), examples):
        raw = yaml.safe_load(body)
        assert raw.keys() <= Config.model_fields.keys()
        assert raw["data_dir"] == "/var/lib/tokenflash"
        assert not {"token", "bootstrap_password", "insecure_tls"}.intersection(raw)
        path = tmp_path / f"{role}.yaml"
        path.write_text(body, encoding="utf-8")
        args = ["--config-file", str(path), "--data-dir", str(tmp_path / role)]
        if role == "worker":
            monkeypatch.setenv("TOKENFLASH_TOKEN", "local-test-registration")
        cfg = start.parse_args(parser.parse_args(args))
        assert cfg.server_role().value == role
        assert Path(cfg.data_dir) == tmp_path / role
        if role == "server":
            assert not cfg.server_url
            assert cfg.usage_ingest_port == 30081
            assert cfg.gateway_watch_isolation.value == "auto"
            assert ext_auth_override(cfg).failure_mode_allow_authenticated is False
            assert cfg.ota_server_url is None
        else:
            assert cfg.server_url == "https://tokenflash.example.com"
            assert cfg.worker_name == "inference-worker-01"
            assert cfg.token == "local-test-registration"
            assert not cfg.usage_ingest_enabled()


@pytest.mark.parametrize(
    "lang", ["docs", "docs-i18n/zh", "docs-i18n/ja", "docs-i18n/ko"]
)
@pytest.mark.skipif(not shutil.which("bash"), reason="container command uses Bash")
def test_offline_import_manual(parser, tmp_path, lang):
    guide = (ROOT / lang / "migration.md").read_text(encoding="utf-8")
    check, preview = re.findall(r"^\x60{3}bash\n(.*?)^\x60{3}$", guide, re.M | re.S)
    assert '--source "$SOURCE_NAMESPACE" --check' in check
    assert "tokenflash-data-dir" in guide
    assert "/var/lib/tokenflash" in guide and "--k8s-data-ready" in guide
    assert "--privileged" not in preview and "docker.sock" not in preview
    copy = tmp_path / "AI team's data"
    copy.mkdir()
    env = {"MIGRATION_COPY": str(copy), "TOKENFLASH_IMAGE": "demo:local"}
    cmd = ["bash", "-c", "docker() { printf '%s\\n' \"$@\"; }\n" + preview]

    def run():
        return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=5)

    assert run().returncode != 0
    (copy / "database.db").write_bytes(b"offline")
    result = run()
    assert result.returncode == 0
    argv = result.stdout.splitlines()
    assert "TOKENFLASH_DATA_MIGRATION=true" in argv
    assert f"type=bind,src={copy},dst=/var/lib/tokenflash" in argv
    assert argv[argv.index("--network") + 1] == "none"
    args = argv[argv.index("demo:local") + 1 :] + ["--data-dir", str(tmp_path / "data")]
    cfg = start.parse_args(parser.parse_args(args))
    assert cfg.server_role().value == "server" and cfg.database_url is None
    assert cfg.disable_builtin_observability and cfg.gateway_mode.value == "disabled"
    for path in (
        "postgresql/data",
        "postgres/data",
        "run/state_migration_done",
        "run/migration_done",
    ):
        target = copy / path
        target.parent.mkdir(exist_ok=True)
        target.touch()
        rejected = run()
        assert rejected.returncode != 0 and not rejected.stdout
        target.unlink()
