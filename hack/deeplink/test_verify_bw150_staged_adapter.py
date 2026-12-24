import hashlib
import json

import pytest

from verify_bw150_staged_adapter import main


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def package(tmp_path):
    root = tmp_path / "adapter"
    root.mkdir(mode=0o700)
    entry = root / "gpustack_deeplink_staged_adapter.py"
    entry.write_text("raise RuntimeError('must never execute during verification')\n")
    entry.chmod(0o600)
    manifest = root / "adapter-manifest.json"
    manifest.write_text(
        json.dumps({"version": 1, "entries": {entry.name: digest(entry.read_bytes())}})
    )
    manifest.chmod(0o600)
    return root, entry, digest(manifest.read_bytes())


def test_valid_pin_does_not_execute_adapter(tmp_path, capsys):
    root, entry, pin = package(tmp_path)
    assert main(["--root", str(root), "--manifest-sha256", pin]) == 0
    output = capsys.readouterr()
    assert not output.err
    assert json.loads(output.out) == {
        "integrity_verified": True,
        "manifest_sha256": pin,
        "entry_source_sha256": digest(entry.read_bytes()),
        "admission_verified": False,
        "provenance_verified": False,
    }


@pytest.mark.parametrize("case", ["digest", "extra", "modified", "missing", "relative"])
def test_invalid_pin_or_package_fails_closed(tmp_path, capsys, case):
    root, entry, pin = package(tmp_path)
    if case == "digest":
        pin = "sha256:" + "0" * 64
    elif case == "extra":
        (root / "extra.py").write_text("pass")
    elif case == "modified":
        entry.write_text("pass")
    elif case == "missing":
        entry.unlink()
    elif case == "relative":
        root = root.relative_to(tmp_path)
    assert main(["--root", str(root), "--manifest-sha256", pin]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "STAGED_ADAPTER_INTEGRITY_REJECTED" in output.err
    assert str(tmp_path) not in output.err
