import hashlib

from verify_bw150_materials import verify


def test_materials_integrity(tmp_path):
    root = tmp_path / "role"
    root.mkdir()
    asset = root / "fixture.bin"
    asset.write_bytes(b"known data")
    good = hashlib.sha256(b"known data").hexdigest()
    assert verify(root, {"fixture.bin": good}) == []
    assert verify(root, {"fixture.bin": "0" * 64}) == ["content mismatch: fixture.bin"]
    assert verify(root, {"absent.bin": good}) == ["missing or unreadable: absent.bin"]
    assert verify(root, {"../fixture.bin": good}) == [
        "invalid manifest path: ../fixture.bin"
    ]


def test_symlink_outside_bundle_is_refused(tmp_path):
    root = tmp_path / "role"
    root.mkdir()
    outside = tmp_path / "other"
    outside.write_bytes(b"other")
    path = root / "fixture.bin"
    try:
        path.symlink_to(outside)
    except OSError:
        import pytest

        pytest.skip("symlinks unavailable")
    expected = hashlib.sha256(b"other").hexdigest()
    assert verify(root, {"fixture.bin": expected}) == [
        "outside or non-file: fixture.bin"
    ]
