from argparse import Namespace
import json
import os
from pathlib import Path
import shutil

import pytest

from tokenflash import third_party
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

    monkeypatch.setattr(third_party.pkg_resources, "files", files)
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


def packaged(root, system="linux", arch="amd64"):
    import hashlib

    directory = root.parent / "bundled" / f"{system}-{arch}"
    versions = bundle(directory)
    sha = {
        name: hashlib.sha256((directory / name / name).read_bytes()).hexdigest()
        for name in versions
    }
    (directory / "tools.json").write_text(
        json.dumps({"system": system, "arch": arch, "sha256": sha})
    )
    return directory


def test_bundled_pair_works_without_install_or_network(
    tool_root, monkeypatch, tmp_path
):
    default = packaged(tool_root)
    monkeypatch.setattr(
        manager.requests, "get", lambda *a, **kw: pytest.fail("unexpected network")
    )
    instance = ToolsManager()
    assert instance.third_party_bin_path == default
    instance.prepare_tools()
    assert not tool_root.exists()
    assert third_party.executable("gguf-parser") == default / "gguf-parser/gguf-parser"
    from tokenflash.detectors.fastfetch.fastfetch import Fastfetch

    assert Path(Fastfetch._command_executable_path()) == default / "fastfetch/fastfetch"
    archive = tmp_path / "tools.tar.gz"
    instance.save_archive(str(archive))
    assert archive.is_file()
    with pytest.raises(ValueError, match="does not match"):
        ToolsManager(arch="arm64").load_archive(str(archive))
    assert not tool_root.exists()
    instance.load_archive(str(archive))
    assert instance.third_party_bin_path == tool_root
    assert third_party.resolve_tools() == tool_root
    assert (default / "tools.json").is_file()
    (tool_root / "fastfetch/fastfetch").write_text("invalid")
    assert third_party.resolve_tools() == default


def test_damaged_bundle_is_not_repaired_in_place(tool_root, monkeypatch):
    default = packaged(tool_root)
    target = default / "gguf-parser/gguf-parser"
    target.write_text("unexpected contents")
    instance = ToolsManager()
    monkeypatch.setattr(
        manager.requests, "get", lambda *a, **kw: pytest.fail("unexpected network")
    )
    with pytest.raises(ValueError, match="checksum mismatch"):
        instance.prepare_tools()
    assert target.read_text() == "unexpected contents"
    assert not tool_root.exists()


def test_preloaded_overrides_preserve_readonly_copy(tool_root, tmp_path):
    default = packaged(tool_root)
    previous_data = (default / "fastfetch/fastfetch").read_bytes()
    source = tmp_path / "override"
    bundle(source)
    (source / "fastfetch/fastfetch").write_bytes(b"operator override")
    archive = shutil.make_archive(str(tmp_path / "alternate"), "gztar", source)
    manager = ToolsManager()
    manager.load_archive(archive)
    manager.prepare_tools()
    assert third_party.executable("fastfetch").read_bytes() == b"operator override"
    assert (default / "fastfetch/fastfetch").read_bytes() == previous_data


def test_exports_only_include_expected_artifacts(tool_root, tmp_path):
    import tarfile

    bundle(tool_root)
    (tool_root / "unrelated").write_text("private")
    dest = tmp_path / "out.tar.gz"
    ToolsManager().save_archive(str(dest))
    with tarfile.open(dest) as archive:
        assert set(archive.getnames()) == {
            "versions.json",
            "gguf-parser/gguf-parser",
            "fastfetch/fastfetch",
        }


def test_reject_overwriting_installed_tools(tool_root):
    bundle(tool_root)
    with pytest.raises(ValueError, match="outside"):
        ToolsManager().save_archive(str(tool_root / "versions.json"))
    ToolsManager().refresh_tools()


@pytest.mark.parametrize("system", ("linux", "windows", "darwin"))
@pytest.mark.parametrize("arch", ("amd64", "arm64"))
def test_real_release_urls_match_bundled_manifest(system, arch):
    instance = ToolsManager(system=system, arch=arch)
    artifact = json.loads((instance._release_dir / "tools.json").read_text())
    source = artifact["sources"]
    name = instance._get_gguf_parser_platform_name()
    suffix = ".exe" if system == "windows" else ""
    assert source["gguf-parser" + suffix]["url"].endswith(
        f"/gguf-parser-{name}{suffix}"
    )
    platform_name = instance._get_fastfetch_platform_name()
    assert source["fastfetch" + suffix]["url"].endswith(
        f"/fastfetch-{platform_name}.zip"
    )
    third_party.validate_tools(instance._release_dir, system, arch, bundled=True)


@pytest.mark.parametrize("mismatch", ("gguf-parser", "fastfetch", "executable", None))
def test_mirror_matches_release_before_publishing(
    tool_root, tmp_path, monkeypatch, mismatch
):
    import hashlib
    import io
    import zipfile

    before = bundle(tool_root)
    local = packaged(tool_root)
    (tool_root / "marker").write_text("working")
    (local / "LICENSE-gguf-parser").write_text("MIT")
    data = b"example executable"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        member = "fastfetch-linux-amd64/usr/bin/fastfetch"
        archive.writestr(member, b"different" if mismatch == "executable" else data)
    payloads = {"fastfetch": output.getvalue(), "gguf-parser": data}
    manifest = json.loads((local / "tools.json").read_bytes())
    manifest["sources"] = {
        key: {"sha256": hashlib.sha256(payload).hexdigest()}
        for key, payload in payloads.items()
    }
    (local / "tools.json").write_text(json.dumps(manifest))

    def download(_instance, url, destination):
        key = "fastfetch" if url.endswith(".zip") else "gguf-parser"
        Path(destination).write_bytes(b"damaged" if key == mismatch else payloads[key])

    monkeypatch.setattr(ToolsManager, "_download_file", download)
    instance = ToolsManager(tools_download_base_url="https://mirror.example.invalid")
    if mismatch:
        with pytest.raises(ValueError, match="checksum mismatch"):
            instance.refresh_tools()
        assert (tool_root / "marker").read_text() == "working"
    else:
        instance.refresh_tools()
        assert not (tool_root / "marker").exists()
        assert (tool_root / "LICENSE-gguf-parser").read_text() == "MIT"
        assert json.loads((tool_root / "tools.json").read_bytes()) == manifest
        instance.save_archive(str(tmp_path / "export.tgz"))
    assert json.loads((tool_root / "versions.json").read_text()) == before
