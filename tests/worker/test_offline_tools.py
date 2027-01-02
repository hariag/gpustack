from argparse import Namespace
import json
import os
from pathlib import Path
import shutil

import pytest

from tokenflash.cmd.download_tools import run
from tokenflash.worker import tools_manager as manager
from tokenflash.worker.tools_manager import (
    BUILTIN_FASTFETCH_VERSION,
    BUILTIN_GGUF_PARSER_VERSION,
    ToolsManager,
)


@pytest.fixture
def tool_root(tmp_path, monkeypatch):
    root = tmp_path / "package"

    def files(package):
        assert package == "tokenflash.third_party"
        return root

    monkeypatch.setattr(manager.pkg_resources, "files", files)
    monkeypatch.setattr(manager.platform, "system", lambda: "linux")
    monkeypatch.setattr(manager.platform, "arch", lambda: "amd64")
    return root / "bin"


def bundle(path: Path, suffix: str = "", version: str = BUILTIN_FASTFETCH_VERSION):
    path.mkdir(parents=True, exist_ok=True)
    versions = {
        "gguf-parser" + suffix: BUILTIN_GGUF_PARSER_VERSION,
        "fastfetch" + suffix: version,
    }
    (path / "versions.json").write_text(json.dumps(versions), encoding="utf-8")
    for executable in versions:
        folder = path / Path(executable).stem
        folder.mkdir(exist_ok=True)
        (folder / executable).write_bytes(b"example executable")
    return versions


def options(**kwargs):
    defaults = dict(
        load_archive=None,
        save_archive=None,
        tools_download_base_url=None,
        system=None,
        arch=None,
    )
    return Namespace(**{**defaults, **kwargs})


def test_offline_round_trip(tool_root, tmp_path, monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail("The offline CLI must not download tools")

    monkeypatch.setattr(manager.requests, "get", offline)
    source = tmp_path / "source"
    versions = bundle(source)
    archive = shutil.make_archive(str(tmp_path / "input"), "gztar", source)
    run(options(load_archive=archive))
    assert json.loads((tool_root / "versions.json").read_text()) == versions
    target = tool_root / "gguf-parser" / "gguf-parser"
    assert target.read_bytes() == b"example executable"
    if os.name != "nt":
        assert os.access(target, os.X_OK)
    (tool_root / "marker").write_text("retain")
    output = tmp_path / "out.tar.gz"
    run(options(save_archive=str(output)))
    assert output.is_file()
    assert (tool_root / "marker").read_text() == "retain"
    ToolsManager().prepare_tools()
    with pytest.raises(SystemExit):
        run(options(save_archive=str(output), arch="arm64"))
    assert (tool_root / "marker").read_text() == "retain"


@pytest.mark.parametrize("system, suffix", [("linux", ""), ("windows", ".exe")])
def test_load_platform_archive(tool_root, tmp_path, system, suffix):
    source = tmp_path / "source"
    versions = bundle(source, suffix)
    archive = shutil.make_archive(str(tmp_path / "input"), "gztar", source)
    instance = ToolsManager(system=system)
    instance.load_archive(archive)
    assert instance._current_tools_version == versions
    assert (tool_root / "fastfetch" / ("fastfetch" + suffix)).is_file()
    instance.prepare_tools()


@pytest.mark.parametrize("condition", ["version", "missing", "empty", "metadata"])
def test_bad_import_keeps_previous_tools(tool_root, tmp_path, condition):
    before = bundle(tool_root)
    source = tmp_path / "source"
    bundle(
        source, version="old" if condition == "version" else BUILTIN_FASTFETCH_VERSION
    )
    if condition == "missing":
        (source / "gguf-parser" / "gguf-parser").unlink()
    if condition == "empty":
        (source / "fastfetch" / "fastfetch").write_bytes(b"")
    if condition == "metadata":
        (source / "versions.json").write_text("not json")
    archive = shutil.make_archive(str(tmp_path / "input"), "gztar", source)
    with pytest.raises(ValueError):
        ToolsManager().load_archive(archive)
    assert json.loads((tool_root / "versions.json").read_text()) == before
    assert (
        tool_root / "gguf-parser" / "gguf-parser"
    ).read_bytes() == b"example executable"


def test_failed_mirror_keeps_previous_cache(tool_root, monkeypatch):
    before = bundle(tool_root)
    manager = ToolsManager(tools_download_base_url="https://mirror.example.invalid")

    def offline(staged):
        assert staged.third_party_bin_path != tool_root
        assert not staged.versions_file.exists()
        staged.versions_file.write_text("partial")
        raise OSError("interrupted transfer")

    monkeypatch.setattr(ToolsManager, "prepare_tools", offline)
    with pytest.raises(OSError, match="interrupted"):
        manager.refresh_tools()
    assert json.loads((tool_root / "versions.json").read_text()) == before
    assert manager._current_tools_version == before


def test_publish_failure_restores_previous_cache(tool_root, tmp_path, monkeypatch):
    bundle(tool_root)
    (tool_root / "marker").write_text("retain")
    source = tmp_path / "source"
    bundle(source)
    archive = shutil.make_archive(str(tmp_path / "input"), "gztar", source)
    replace = Path.replace

    def fail_once(self, target):
        if target == tool_root and self.name == "bin":
            raise OSError("publish interrupted")
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", fail_once)
    with pytest.raises(OSError, match="publish interrupted"):
        ToolsManager().load_archive(archive)
    assert (tool_root / "marker").read_text() == "retain"


def test_unconfigured_tools_guidance(tool_root):
    with pytest.raises(ValueError, match="TOKENFLASH_TOOLS_DOWNLOAD_BASE_URL"):
        ToolsManager().refresh_tools()
    assert not tool_root.exists()
