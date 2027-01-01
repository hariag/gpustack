import hashlib
import json
import os

import pytest

from gpustack.worker.backends.deeplink_bw150_manifest import (
    model_tree_v1_digest,
    read_model_tree_v1,
)

pytestmark = pytest.mark.skipif(os.name != "posix", reason="BW150 Linux file layout")


def test_deterministic_v1_materialized_tree(tmp_path):
    a, b = [tmp_path / n for n in ("a", "b")]
    for d in (a, b):
        (d / "nested").mkdir(parents=True)
    (a / "z.json").write_bytes(b"config")
    (a / "nested" / "token.json").write_bytes(b"token")
    (b / "nested" / "token.json").write_bytes(b"token")
    (b / "z.json").write_bytes(b"config")
    out = read_model_tree_v1(a)
    assert out == {
        "schema": "gpustack.bw150.model-tree.v1",
        "files": [
            {
                "path": name,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            for name, data in (
                ("nested/token.json", b"token"),
                ("z.json", b"config"),
            )
        ],
    }
    expected = hashlib.sha256(
        json.dumps(
            out, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    assert model_tree_v1_digest(a) == model_tree_v1_digest(b) == "sha256:" + expected
    (b / "z.json").write_bytes(b"CONFIG")
    assert model_tree_v1_digest(a) != model_tree_v1_digest(b)


@pytest.mark.parametrize("case", ["empty", "file-link", "directory-link", "fifo"])
def test_not_a_materialized_tree(case, tmp_path):
    root = tmp_path / "test"
    root.mkdir()
    if case == "file-link":
        outside = tmp_path / "outside"
        outside.write_text("not a fixture model")
        (root / "token.json").symlink_to(outside)
    elif case == "directory-link":
        (root / "linked").symlink_to(tmp_path, target_is_directory=True)
    elif case == "fifo":
        os.mkfifo(root / "fifo")
    with pytest.raises(ValueError):
        model_tree_v1_digest(root)


def test_rename_changes_relative_identity(tmp_path):
    a = tmp_path / "a.bin"
    a.write_bytes(b"\x01")
    old = model_tree_v1_digest(tmp_path)
    a.rename(tmp_path / "b.bin")
    assert model_tree_v1_digest(tmp_path) != old
